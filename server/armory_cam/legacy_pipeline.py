"""Stages 1b, 2 & 3: Legacy Lift Video Classification, Trimming & Iron-Plate Reader.

Models & Guardrails (per D061, D067):
  - Stage 2: ``gemini-flash-latest`` (``ThinkingLevel.HIGH``, ``MEDIA_RESOLUTION_HIGH``)
    over ``720p @ 4 fps`` video (audio stripped). Zero silent drops: non-lifts are
    tagged ``is_lift=False`` / ``verdict="NOT_A_LIFT"`` and stay recoverable in UI.
  - Scope (D061): Extracts ONLY Date/Timestamp, Exercise, Set, Reps, Weight.
    No warm-up vs working-set classification and no VBT/rep-speed labeling.
  - Trim Rule (D067):
      * Barbell / Smith / Cable / Weight-Stack Machines: ~0.5 s before bar/plates/stack
        first move -> ~0.5 s after they settle completely still.
      * Dumbbells / Pull-Ups / Sit-Ups / Bodyweight: ~0.5 s before Rep 1 motion ->
        ~0.5 s after final rep finishes.
  - Stage 3: Multi-frame sharpest-view selection + high-res dual-sleeve/DB/stack crop
    sheet + Home-Gym Stepped Iron-Plate Solver (``{45, 25, 10, 5, 2.5, 1.25}`` lb per
    side, NO 35 lb plates; bright green = 2.5 lb / older tiny iron = 2.5 lb; white =
    1.25 lb only ever white) + optional few-shot labeled reference bank
    (``plate_refs/refs.json``) + ``gemini-pro-latest`` (``ThinkingLevel.HIGH``).
  - Non-destructive trimmer: ``CLEAN`` clips stream-copy (``-c copy``); loose clips
    re-encode with ``h264_nvenc p7 CQ 17`` (automatic ``libx264 -crf 18`` fallback)
    keeping audio and portrait rotation intact. Never modifies ``raw/``.

Usage:
    python server/armory_cam/legacy_pipeline.py --stage2 --stage3 --workers 3
    python server/armory_cam/legacy_pipeline.py --stage3 --clip-id <id> --force
    python server/armory_cam/legacy_pipeline.py --trim-all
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
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import gemini_video_referee as gvr  # noqa: E402
import gemini_vision_triage as gvt  # noqa: E402
import legacy_takeout_pull as ltp  # noqa: E402

REPO_ROOT = _HERE.parent.parent
LIBRARY_TS_PATH = REPO_ROOT / "src" / "lifts" / "library.ts"
DEFAULT_LEGACY_ROOT = ltp.DEFAULT_LEGACY_ROOT
STAGE2_MODEL = "gemini-flash-latest"
STAGE3_MODEL = "gemini-pro-latest"
GEMINI_HTTP_TIMEOUT_MS = 240_000  # 4 minutes (HttpOptions.timeout is in milliseconds)

HOME_PLATE_DENOMS_LB: tuple[float, ...] = (45.0, 25.0, 10.0, 5.0, 2.5, 1.25)
HOME_PLATE_SET = set(HOME_PLATE_DENOMS_LB)
STANDARD_BAR_TARE_LB = 45.0
SMITH_BAR_TARE_LB = 50.0  # per D088
OWNER_REF_SHEET_PATH = Path(r"S:\ArmoryCam\owner_profile\owner_reference_sheet.jpg")
LEGACY_MODEL_RATES_PER_M: dict[str, tuple[float, float]] = {
    "gemini-flash-latest": (0.50, 3.00),
    "gemini-pro-latest": (2.00, 12.00),
}
_USAGE_LEDGER_LOCK = threading.Lock()
_BATCH_CHUNK_MAX_BYTES = 120 * 1024 * 1024  # 120 MB per Batch JSONL upload chunk

VALID_EQUIPS = ("bb", "db", "smith", "cable", "machine", "bw", "other")
VALID_VENUES = ("home", "commercial", "unknown")
VALID_VERDICTS = (
    "CLEAN",
    "TRIM_LOOSE",
    "CUT_SHORT",
    "MULTI_SET",
    "NOT_A_LIFT",
    "NEEDS_HUMAN_REVIEW",
)
VALID_VISIBILITY = ("clear", "partial", "occluded", "not_applicable")

_NVENC_AVAIL: bool | None = None
_MANIFEST_EDIT_LOCK = threading.Lock()
_YOLO_POSE_MODEL: Any = None
_YOLO_POSE_LOAD_FAILED = False
_YOLO_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Canonical Armory Fit Exercise Library Loader (from src/lifts/library.ts)
# ---------------------------------------------------------------------------

def slugify_exercise(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


# Exercises Dave never performs in his home/legacy vault — excluded from AI prompts & dropdowns, coerced if hallucinated
BANNED_LEGACY_EX_IDS = frozenset({"rack-pull"})


def load_armory_library(library_ts: Path = LIBRARY_TS_PATH) -> list[dict[str, Any]]:
    """Parse canonical exercises directly from ``src/lifts/library.ts`` ``RAW`` block."""
    if not library_ts.exists():
        return []
    text = library_ts.read_text(encoding="utf-8")
    m = re.search(r"const\s+RAW\s*=\s*`(.*?)`;", text, re.DOTALL)
    if not m:
        return []
    raw = m.group(1)
    type_map = {"w": "weight", "b": "bodyweight", "t": "time"}
    out: list[dict[str, Any]] = []
    cur_group = "Other"
    for line in raw.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("#"):
            cur_group = s.lstrip("#").strip() or cur_group
            continue
        parts = s.split("|")
        if len(parts) < 4:
            continue
        name, equip, tp, primary = parts[0].strip(), parts[1].strip(), parts[2].strip(), parts[3].strip()
        alias = parts[5].strip() if len(parts) > 5 else ""
        ex_id = slugify_exercise(name)
        if ex_id in BANNED_LEGACY_EX_IDS:
            continue
        out.append({
            "id": ex_id,
            "name": name,
            "group": cur_group,
            "equip": equip,
            "type": type_map.get(tp, "weight"),
            "primary": [p for p in primary.split(",") if p],
            "alias": alias,
        })
    return out


def library_by_id(library_ts: Path = LIBRARY_TS_PATH) -> dict[str, dict[str, Any]]:
    return {e["id"]: e for e in load_armory_library(library_ts)}


def _compact_library_prompt_block(exercises: list[dict[str, Any]]) -> str:
    return "\n".join(f"- {e['id']} ({e['name']}, equip={e['equip']})" for e in exercises)


# ---------------------------------------------------------------------------
# Home-Gym Stepped Iron-Plate Constraint Solver
# ---------------------------------------------------------------------------

def solve_home_gym_plates(
    plates_per_side_lb: list[float] | None,
    bar_tare_lb: float | None,
    equip: str,
    venue: str = "home",
) -> dict[str, Any]:
    """Validate and compute load against Dave's home-gym stepped iron plate inventory.

    Home-gym barbell plates (per side):
      - Stepped outer diameters: 45 (largest) > 25 > 10 > 5 (NO 35 lb plates!)
      - Micro-plates: 2.5 lb (bright green, or tiny iron on older clips),
        1.25 lb (white ONLY ever white).
    Commercial gym clips bypass home-gym constraints and are flagged ``needs_verify``.
    """
    eq = str(equip or "other").lower()
    vn = str(venue or "unknown").lower()
    raw_plates = [round(float(p), 2) for p in (plates_per_side_lb or []) if p is not None and float(p) > 0]
    default_tare = STANDARD_BAR_TARE_LB if eq == "bb" else (SMITH_BAR_TARE_LB if eq == "smith" else 0.0)
    tare = float(bar_tare_lb) if bar_tare_lb is not None else default_tare

    if vn == "commercial":
        total = tare + 2.0 * sum(raw_plates) if eq in ("bb", "smith") and raw_plates else None
        return {
            "solver_applied": False,
            "solver_valid": False,
            "needs_verify": True,
            "effective_bar_tare_lb": tare,
            "computed_total_lb": round(total, 2) if total is not None else None,
            "normalized_plates_per_side_lb": sorted(raw_plates, reverse=True),
            "invalid_plates_lb": [],
            "notes": "commercial gym — home-gym plate constraint bypassed",
        }

    if eq not in ("bb", "smith"):
        return {
            "solver_applied": False,
            "solver_valid": True,
            "needs_verify": False,
            "effective_bar_tare_lb": 0.0,
            "computed_total_lb": None,
            "normalized_plates_per_side_lb": raw_plates,
            "invalid_plates_lb": [],
            "notes": f"non-barbell equipment ({eq})",
        }

    invalid: list[float] = []
    snapped: list[float] = []
    for p in raw_plates:
        matched = None
        for denom in HOME_PLATE_DENOMS_LB:
            if abs(p - denom) <= 0.15:
                matched = denom
                break
        if matched is None:
            invalid.append(p)
        else:
            snapped.append(matched)

    # Check common illegal tare assumptions (home Olympic bar = 45 lb; reject 0.0 lb on barbell)
    tare_ok = True
    notes: list[str] = []
    if eq == "bb" and tare not in (45.0, 20.0, 15.0, 25.0, 35.0):
        tare_ok = False
        notes.append(f"unusual bar tare {tare:g} lb")
    if invalid:
        notes.append(f"non-inventory plate(s) per side: {invalid} (no 35 lb plates in home gym)")
    if 35.0 in invalid:
        notes.append("replaced-check: Dave owns NO 35 lb plates — verify if 25+10 or 45")

    valid = (len(invalid) == 0) and tare_ok
    computed = round(tare + 2.0 * sum(snapped), 2) if not invalid else round(tare + 2.0 * sum(raw_plates), 2)

    # Suggest nearby legal loads when an invalid plate (like 35 lb) was guessed
    suggestions: list[float] = []
    if invalid and eq == "bb":
        alt_total_25 = tare + 2.0 * sum(25.0 if abs(p - 35.0) <= 0.15 else p for p in raw_plates)
        alt_total_45 = tare + 2.0 * sum(45.0 if abs(p - 35.0) <= 0.15 else p for p in raw_plates)
        for cand in sorted({round(alt_total_25, 2), round(alt_total_45, 2)}):
            if cand >= tare:
                suggestions.append(cand)

    return {
        "solver_applied": True,
        "solver_valid": valid,
        "needs_verify": not valid,
        "effective_bar_tare_lb": tare,
        "computed_total_lb": computed,
        "normalized_plates_per_side_lb": sorted(snapped if not invalid else raw_plates, reverse=True),
        "invalid_plates_lb": invalid,
        "suggestions_lb": suggestions,
        "notes": "; ".join(notes) if notes else "valid home-gym stepped iron stack",
    }


def decompose_home_gym_weight(total_lb: float | None, equip: str = "bb") -> list[float]:
    """Greedily decompose a home-gym barbell/Smith total weight into per-side plates."""
    if total_lb is None:
        return []
    eq = str(equip or "bb").lower().strip()
    if eq not in ("bb", "smith"):
        return []
    tare = SMITH_BAR_TARE_LB if eq == "smith" else STANDARD_BAR_TARE_LB
    rem_per_side = (float(total_lb) - tare) / 2.0
    if rem_per_side < -0.05:
        return []
    if abs(rem_per_side) <= 0.05:
        return []
    plates: list[float] = []
    for denom in HOME_PLATE_DENOMS_LB:
        while rem_per_side >= denom - 0.05:
            plates.append(denom)
            rem_per_side -= denom
    return plates if abs(rem_per_side) <= 0.05 else []


def format_plate_math_str(
    plates_per_side_lb: list[float] | None,
    bar_tare_lb: float | None,
    total_lb: float | None,
    equip: str = "bb",
) -> str:
    if not plates_per_side_lb:
        return f"{total_lb:g} lb" if total_lb is not None else "unknown"
    default_tare = SMITH_BAR_TARE_LB if str(equip or "").lower() == "smith" else STANDARD_BAR_TARE_LB
    tare = float(bar_tare_lb) if bar_tare_lb is not None else default_tare
    p_str = ", ".join(f"{float(p):g}" for p in plates_per_side_lb)
    calc = tare + 2.0 * sum(float(p) for p in plates_per_side_lb)
    return f"{tare:g} bar + 2 × [{p_str}] = {calc:g} lb"


# ---------------------------------------------------------------------------
# Reference Bank (plate_refs/refs.json)
# ---------------------------------------------------------------------------

def load_plate_refs(root: Path = DEFAULT_LEGACY_ROOT) -> list[dict[str, Any]]:
    rp = root / "plate_refs" / "refs.json"
    if not rp.exists():
        return []
    try:
        data = json.loads(rp.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [r for r in data if isinstance(r, dict) and r.get("image_path")]
    except Exception:
        pass
    return []


def save_plate_refs(refs: list[dict[str, Any]], root: Path = DEFAULT_LEGACY_ROOT) -> None:
    pdir = root / "plate_refs"
    pdir.mkdir(parents=True, exist_ok=True)
    rp = pdir / "refs.json"
    tmp = rp.with_name(f".refs.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(refs, indent=2), encoding="utf-8")
    os.replace(tmp, rp)


def pick_few_shot_refs(
    refs: list[dict[str, Any]],
    equip: str,
    limit: int = 4,
    exclude_clip_id: str | None = None,
) -> list[dict[str, Any]]:
    excl = str(exclude_clip_id or "").strip()
    valid = [
        r for r in refs
        if Path(str(r.get("image_path") or "")).exists()
        and (not excl or str(r.get("clip_id") or "").strip() != excl)
    ]
    if not valid:
        return []
    same_eq = [r for r in valid if str(r.get("equip") or "") == equip]
    pool = same_eq if len(same_eq) >= 2 else valid
    # Spread across different total weights so model sees diverse diameters/counts
    pool_sorted = sorted(pool, key=lambda r: float(r.get("weight_lb") or 0.0))
    if len(pool_sorted) <= limit:
        return pool_sorted
    idxs = [round(i * (len(pool_sorted) - 1) / (limit - 1)) for i in range(limit)]
    picked: list[dict[str, Any]] = []
    seen: set[int] = set()
    for i in idxs:
        if i not in seen:
            picked.append(pool_sorted[i])
            seen.add(i)
    return picked


# ---------------------------------------------------------------------------
# Frame Extraction, Sharpness Selection, Thumb & Dual-Sleeve Plate Sheet
# ---------------------------------------------------------------------------

def _get_yolo_pose() -> Any:
    global _YOLO_POSE_MODEL, _YOLO_POSE_LOAD_FAILED
    if _YOLO_POSE_LOAD_FAILED:
        return None
    if _YOLO_POSE_MODEL is not None:
        return _YOLO_POSE_MODEL
    with _YOLO_LOCK:
        if _YOLO_POSE_MODEL is not None:
            return _YOLO_POSE_MODEL
        try:
            from ultralytics import YOLO  # type: ignore
            candidates = [
                REPO_ROOT / "yolo11n-pose.pt",
                Path(r"S:\ArmoryCam\models\yolo11n-pose.pt"),
                _HERE / "yolo11n-pose.pt",
            ]
            hit = next((c for c in candidates if c.exists()), None)
            if hit is None:
                _YOLO_POSE_LOAD_FAILED = True
                return None
            _YOLO_POSE_MODEL = YOLO(str(hit))
            return _YOLO_POSE_MODEL
        except Exception:
            _YOLO_POSE_LOAD_FAILED = True
            return None


def _laplacian_sharpness(bgr: np.ndarray) -> float:
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _resize_keep_aspect(bgr: np.ndarray, max_w: int = 320, max_h: int = 480) -> np.ndarray:
    h, w = bgr.shape[:2]
    scale = min(max_w / max(1, w), max_h / max(1, h), 1.0)
    if scale >= 0.999:
        return bgr
    return cv2.resize(bgr, (max(2, int(w * scale)), max(2, int(h * scale))), interpolation=cv2.INTER_AREA)


def generate_poster_thumb(video_path: Path, out_jpg: Path, at_sec: float | None = None) -> bool:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return False
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        dur = nf / fps if fps > 0 else 0.0
        target = at_sec if at_sec is not None else min(max(0.5, dur * 0.35), max(0.0, dur - 0.1))
        cap.set(cv2.CAP_PROP_POS_MSEC, target * 1000.0)
        ok, frame = cap.read()
        if not ok or frame is None:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = cap.read()
        if not ok or frame is None:
            return False
        thumb = _resize_keep_aspect(frame, max_w=360, max_h=480)
        out_jpg.parent.mkdir(parents=True, exist_ok=True)
        return bool(cv2.imwrite(str(out_jpg), thumb, [cv2.IMWRITE_JPEG_QUALITY, 82]))
    finally:
        cap.release()


def _detect_sleeve_crops(frame: np.ndarray, equip: str) -> list[tuple[str, np.ndarray]]:
    """Return 2 high-res zoomed crops targeting loaded sleeves / DBs / weight stack."""
    h, w = frame.shape[:2]
    model = _get_yolo_pose()
    if model is not None:
        try:
            with _YOLO_LOCK:
                res = model.predict(frame, verbose=False, imgsz=640, conf=0.25)
            if res and len(res[0].keypoints) > 0:
                kpts = res[0].keypoints.xy[0].cpu().numpy()
                confs = res[0].keypoints.conf[0].cpu().numpy() if res[0].keypoints.conf is not None else None
                # COCO indices: 5=L_sh, 6=R_sh, 9=L_wr, 10=R_wr, 11=L_hip, 12=R_hip
                if equip in ("bb", "smith") and kpts.shape[0] >= 13:
                    l_wr, r_wr = kpts[9], kpts[10]
                    l_sh, r_sh = kpts[5], kpts[6]
                    l_hip, r_hip = kpts[11], kpts[12]
                    wr_ok = (
                        all((p[0] > 1 and p[1] > 1) for p in (l_wr, r_wr))
                        and (confs is None or (float(confs[9]) > 0.35 and float(confs[10]) > 0.35))
                    )
                    sh_ok = (
                        all((p[0] > 1 and p[1] > 1) for p in (l_sh, r_sh))
                        and (confs is None or (float(confs[5]) > 0.35 and float(confs[6]) > 0.35))
                    )
                    if wr_ok and sh_ok:
                        bar_y = float((l_wr[1] + r_wr[1]) * 0.5)
                    elif sh_ok and all((p[0] > 1 and p[1] > 1) for p in (l_hip, r_hip)):
                        bar_y = float((l_sh[1] + r_sh[1] + l_hip[1] + r_hip[1]) * 0.25)
                    else:
                        bar_y = -1.0

                    if bar_y > 0.0:
                        bar_y = max(float(h) * 0.12, min(float(h) * 0.80, bar_y))
                        crop_w = int(max(w * 0.44, 240))
                        crop_h = int(max(h * 0.34, 240))
                        y1 = max(0, min(h - crop_h, int(bar_y - crop_h * 0.5)))
                        y2 = min(h, y1 + crop_h)
                        if wr_ok:
                            lx1 = max(0, min(w - crop_w, int(min(float(l_wr[0]), float(r_wr[0])) - crop_w * 0.85)))
                            rx2 = min(w, max(crop_w, int(max(float(l_wr[0]), float(r_wr[0])) + crop_w * 0.85)))
                            rx1 = max(0, rx2 - crop_w)
                        else:
                            lx1 = 0
                            rx1 = max(0, w - crop_w)
                        # Always ensure edge-anchored generous unclipped sleeve crops on diagonal/front views
                        if lx1 > int(w * 0.14):
                            lx1 = 0
                        if (rx1 + crop_w) < int(w * 0.86):
                            rx1 = max(0, w - crop_w)
                        return [
                            ("L Sleeve", frame[y1:y2, lx1:min(w, lx1 + crop_w)]),
                            ("R Sleeve", frame[y1:y2, rx1:min(w, rx1 + crop_w)]),
                        ]
                elif equip == "db" and kpts.shape[0] >= 11:
                    l_wr, r_wr = kpts[9], kpts[10]
                    wr_ok = (
                        all(p[0] > 1 and p[1] > 1 for p in (l_wr, r_wr))
                        and (confs is None or (float(confs[9]) > 0.35 and float(confs[10]) > 0.35))
                    )
                    if wr_ok:
                        cw = int(max(w * 0.28, 200))
                        ch = int(max(h * 0.24, 200))
                        out_db: list[tuple[str, np.ndarray]] = []
                        for label, pt in (("L DB", l_wr), ("R DB", r_wr)):
                            x1 = max(0, min(w - cw, int(pt[0] - cw * 0.5)))
                            y1 = max(0, min(h - ch, int(pt[1] - ch * 0.5)))
                            out_db.append((label, frame[y1:min(h, y1 + ch), x1:min(w, x1 + cw)]))
                        return out_db
        except Exception:
            pass

    # Deterministic high-res fallback crops (full left/right barbell ends or central stack zones)
    if equip in ("cable", "machine"):
        cw = int(w * 0.45)
        ch = int(h * 0.58)
        y1 = int(h * 0.24)
        return [
            ("Left Stack", frame[y1:min(h, y1 + ch), 0:cw]),
            ("Right Stack", frame[y1:min(h, y1 + ch), max(0, w - cw):w]),
        ]
    cw = int(w * 0.46)
    ch = int(h * 0.42)
    y1 = int(h * 0.22)
    return [
        ("Left Zone", frame[y1:min(h, y1 + ch), 0:cw]),
        ("Right Zone", frame[y1:min(h, y1 + ch), max(0, w - cw):w]),
    ]


def _stamp_label(img: np.ndarray, text: str) -> np.ndarray:
    out = img.copy()
    cv2.rectangle(out, (0, 0), (min(out.shape[1], max(140, len(text) * 10 + 18)), 30), (10, 14, 22), -1)
    cv2.putText(out, text, (8, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (240, 248, 255), 2, cv2.LINE_AA)
    return out


def _fit_panel(img: np.ndarray, panel_w: int, panel_h: int) -> np.ndarray:
    h, w = img.shape[:2]
    scale = min(panel_w / max(1, w), panel_h / max(1, h))
    rw, rh = max(2, int(w * scale)), max(2, int(h * scale))
    resized = cv2.resize(img, (rw, rh), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    canvas = np.full((panel_h, panel_w, 3), (12, 17, 26), dtype=np.uint8)
    ox = (panel_w - rw) // 2
    oy = (panel_h - rh) // 2
    canvas[oy:oy + rh, ox:ox + rw] = resized
    return canvas


def build_plate_inspection_sheet(
    video_path: Path,
    out_jpg: Path,
    *,
    start_sec: float,
    end_sec: float,
    equip: str,
) -> dict[str, Any]:
    """Extract sharpest active-lift frames across [start_sec, end_sec] with zero-pillarbox portrait layout.

    - Portrait (h > w): 1480x840 sheet — Left 520x840 full context, Right 2x2 large 480x420 L/R sleeve crops.
    - Landscape (w >= h): 1520x820 sheet — Top 2x 760x440 context views, Bottom 4x 380x380 sleeve crops.
    """
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return {"ok": False, "error": "cannot_open_video"}
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        dur = nf / fps if fps > 0 else 0.0
        s = max(0.0, min(dur, float(start_sec)))
        e = max(s + 0.2, min(dur, float(end_sec) if end_sec > s else dur))
        fracs = (0.25, 0.38, 0.50, 0.62, 0.74, 0.84)
        cands: list[tuple[float, float, np.ndarray]] = []
        for f in fracs:
            t = max(0.0, min(max(0.0, dur - 0.05), s + (e - s) * f))
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            ok, frame = cap.read()
            if ok and frame is not None:
                cands.append((_laplacian_sharpness(frame), t, frame))
        if not cands:
            return {"ok": False, "error": "no_frames_read"}

        # Sort sharpest first, while preferring two temporally separated active-lift frames for parallax
        cands.sort(key=lambda x: x[0], reverse=True)
        chosen: list[tuple[float, float, np.ndarray]] = [cands[0]]
        for c in cands[1:]:
            if abs(c[1] - chosen[0][1]) >= max(1.0, (e - s) * 0.20):
                chosen.append(c)
                break
        if len(chosen) < 2 and len(cands) >= 2:
            chosen.append(cands[1])

        fh, fw = chosen[0][2].shape[:2]
        if fh > fw:
            # Zero-pillarbox portrait layout (1480x840)
            ctx_panel = _stamp_label(_fit_panel(chosen[0][2], 520, 840), f"View 1 @ {chosen[0][1]:.1f}s")
            right_rows: list[np.ndarray] = []
            for i, (_, t, fr) in enumerate(chosen[:2]):
                crops = _detect_sleeve_crops(fr, equip)
                row_tiles: list[np.ndarray] = []
                for lbl, crop in crops[:2]:
                    row_tiles.append(_stamp_label(_fit_panel(crop, 480, 420), f"V{i + 1} {lbl} ({t:.1f}s)"))
                while len(row_tiles) < 2:
                    row_tiles.append(np.full((420, 480, 3), (12, 17, 26), dtype=np.uint8))
                right_rows.append(np.hstack(row_tiles[:2]))
            if len(right_rows) == 1:
                right_rows.append(right_rows[0].copy())
            right_col = np.vstack(right_rows[:2])
            sheet = np.hstack([ctx_panel, right_col])
        else:
            # Landscape layout (1520x820)
            top_panels = [
                _stamp_label(_fit_panel(fr, 760, 440), f"View {i + 1} @ {t:.1f}s")
                for i, (_, t, fr) in enumerate(chosen[:2])
            ]
            if len(top_panels) == 1:
                top_panels.append(top_panels[0].copy())
            top_row = np.hstack(top_panels[:2])

            bot_tiles: list[np.ndarray] = []
            for i, (_, t, fr) in enumerate(chosen[:2]):
                crops = _detect_sleeve_crops(fr, equip)
                for lbl, crop in crops[:2]:
                    bot_tiles.append(_stamp_label(_fit_panel(crop, 380, 380), f"V{i + 1} {lbl} ({t:.1f}s)"))
            while len(bot_tiles) < 4:
                bot_tiles.append(np.full((380, 380, 3), (12, 17, 26), dtype=np.uint8))
            bot_row = np.hstack(bot_tiles[:4])
            sheet = np.vstack([top_row, bot_row])

        out_jpg.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(out_jpg), sheet, [cv2.IMWRITE_JPEG_QUALITY, 90])
        return {
            "ok": True,
            "path": str(out_jpg),
            "width": int(sheet.shape[1]),
            "height": int(sheet.shape[0]),
            "sample_times_sec": [round(t, 2) for _, t, _ in chosen[:2]],
        }
    finally:
        cap.release()


# ---------------------------------------------------------------------------
# Stage 2: gemini-flash-latest Video Classification, Reps & Trim Boundaries
# ---------------------------------------------------------------------------

STAGE2_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "is_lift": {"type": "boolean"},
        "is_owner": {"type": "boolean"},
        "ex_id": {"type": "string"},
        "ex_name_guess": {"type": "string"},
        "equip": {"type": "string", "enum": list(VALID_EQUIPS)},
        "venue": {"type": "string", "enum": list(VALID_VENUES)},
        "verdict": {"type": "string", "enum": list(VALID_VERDICTS)},
        "set_count": {"type": "integer"},
        "start_sec": {"type": "number", "nullable": True},
        "end_sec": {"type": "number", "nullable": True},
        "estimated_reps": {"type": "integer", "nullable": True},
        "confidence": {"type": "number"},
        "reason": {"type": "string"},
        "sets": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "start_sec": {"type": "number"},
                    "end_sec": {"type": "number"},
                    "reps": {"type": "integer", "nullable": True},
                },
                "required": ["start_sec", "end_sec", "reps"],
            },
        },
    },
    "required": [
        "is_lift",
        "is_owner",
        "ex_id",
        "ex_name_guess",
        "equip",
        "venue",
        "verdict",
        "set_count",
        "start_sec",
        "end_sec",
        "estimated_reps",
        "confidence",
        "reason",
        "sets",
    ],
}

STAGE2_SYSTEM_BASE = """You are classifying a personal phone video from a lifter's camera roll (may be a gym lifting clip OR a non-gym video like family, dogs, house, driving, outdoor scenery, or cardio).

DO NOT classify warm-up vs. working sets and DO NOT comment on rep speed or bar velocity.
Your ONLY job is:
1. Determine `is_owner`: when an owner reference sheet of Dave is provided first, set `is_owner=true` ONLY if the person actively performing the lift matches Dave (or is clearly Dave in his home gym). If the video features a different person (coaching video, YouTube creator, screen recording, friend, or spectator), set `is_owner=false`, `is_lift=false`, `verdict="NOT_A_LIFT"`, `ex_id="other"`, `set_count=0`, `sets=[]`.
2. Determine `is_lift` (true ONLY if Dave is actually performing a strength/resistance training exercise or bodyweight lift). Non-gym videos, cardio-only videos, empty gym footage, or walking/resting only => `is_lift=false`, `verdict="NOT_A_LIFT"`, `ex_id="other"`, `set_count=0`, `sets=[]`.
3. Map the exercise to the SINGLE best canonical `ex_id` from the list below (or `"other"` if genuinely not in the list). Put the plain name in `ex_name_guess`.
   - CRITICAL: Dave does NOT perform `rack-pull`s in his home gym — any barbell deadlift pulled from the floor, rubber mats, or blocks is `deadlift` (or `sumo-deadlift` / `romanian-deadlift`), NEVER `rack-pull`.
4. Determine `equip` (`bb|db|smith|cable|machine|bw|other`).
5. Determine `venue`:
   - `home`: home basement/garage gym (black/grey stepped iron plates, Rogue-style power rack, Smith machine + cable tower, dark rubber mats, concrete/drywall/basement ceiling).
   - `commercial`: clearly a commercial/public gym or competition meet (branded racks, other gym-goers, rows of matching machines, calibrated IPF kg plates, bumper plates, bright retail lighting).
   - `unknown`: unclear.
6. Apply the uniform ~0.5s trim boundary standard (D067):
   - Barbell, Smith Machine, Cable & Weight-Stack Machines: `start_sec` = ~0.5s before bar/plates/stack first move (unrack or first stack lift); `end_sec` = ~0.5s after they settle completely still.
   - Dumbbells, Pull-Ups, Sit-Ups & Bodyweight: `start_sec` = ~0.5s before Rep 1 motion begins; `end_sec` = ~0.5s after final rep finishes.
   - FAILED / MISSED FINAL REP RULE (CRITICAL): If the lifter attempts another rep after the last completed rep and fails/bails onto safety pins, straps, spotter hands, or floor, `end_sec` MUST INCLUDE THE ENTIRE FAILED REP ATTEMPT all the way until the bar/weights settle completely still on the safeties/hooks/floor + ~0.5s! NEVER cut `end_sec` at the last completed rep when a failed attempt follows (`estimated_reps` still counts ONLY completed reps).
   - Keep ALL timestamps strictly within `[0.0, video_duration_sec]`.
   - If the clip is already tight (within ~0.5s of start/end), mark `verdict="CLEAN"`. If 3+ seconds of extra idle/setup/walk-away exist, mark `verdict="TRIM_LOOSE"`. If multiple separate sets with rest breaks appear, mark `verdict="MULTI_SET"` and populate `sets[]`.
7. Count `estimated_reps` accurately (null if not countable or not a lift).
8. Keep `reason` <= 160 chars.

CANONICAL EXERCISES:
"""


def estimate_legacy_cost_usd(model: str, usage: dict[str, int] | None, *, batch: bool = False) -> float:
    u = usage or {}
    in_tok = max(0, int(u.get("prompt") or u.get("prompt_tokens") or u.get("promptTokenCount") or 0))
    out_tok = max(0, int(u.get("output") or u.get("output_tokens") or u.get("candidatesTokenCount") or 0))
    think_tok = max(0, int(u.get("thoughts") or u.get("thinking_tokens") or u.get("thoughtsTokenCount") or 0))
    in_rate, out_rate = LEGACY_MODEL_RATES_PER_M.get(str(model or "").strip(), LEGACY_MODEL_RATES_PER_M[STAGE2_MODEL])
    usd = (in_tok * in_rate + (out_tok + think_tok) * out_rate) / 1_000_000.0
    if batch:
        usd *= 0.5
    return usd


def record_legacy_usage(
    root: Path,
    *,
    stage: str,
    model: str,
    clip_id: str,
    usage: dict[str, int] | None,
    batch: bool = False,
) -> dict[str, Any]:
    """Append isolated legacy API usage to ``<root>/legacy_api_usage.jsonl``."""
    u = usage or {}
    est_usd = estimate_legacy_cost_usd(model, u, batch=batch)
    row = {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "stage": str(stage),
        "model": str(model),
        "batch": bool(batch),
        "clip_id": str(clip_id),
        "prompt": int(u.get("prompt") or 0),
        "output": int(u.get("output") or 0),
        "thoughts": int(u.get("thoughts") or 0),
        "total": int(u.get("total") or 0),
        "est_usd": round(est_usd, 6),
    }
    p = root / "legacy_api_usage.jsonl"
    with _USAGE_LEDGER_LOCK:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row) + "\n")
        except OSError:
            pass
    return row


def _resolve_media_res_enum(types: Any, media_res: str) -> Any:
    if not hasattr(types, "MediaResolution"):
        return None
    mapping = {
        "low": types.MediaResolution.MEDIA_RESOLUTION_LOW,
        "medium": types.MediaResolution.MEDIA_RESOLUTION_MEDIUM,
        "high": types.MediaResolution.MEDIA_RESOLUTION_HIGH,
    }
    return mapping.get(str(media_res or "low").lower().strip(), types.MediaResolution.MEDIA_RESOLUTION_LOW)


def _resolve_thinking_enum(types: Any, thinking: str) -> Any:
    if not hasattr(types, "ThinkingLevel"):
        return None
    mapping = {
        "low": types.ThinkingLevel.LOW,
        "medium": types.ThinkingLevel.MEDIUM,
        "high": types.ThinkingLevel.HIGH,
    }
    return mapping.get(str(thinking or "medium").lower().strip(), types.ThinkingLevel.MEDIUM)


def _extract_usage(resp: Any) -> dict[str, int]:
    """Safely extract Gemini ``usage_metadata`` token counts (defaults missing/None to 0)."""
    um = getattr(resp, "usage_metadata", None)
    if um is None:
        return {"prompt": 0, "output": 0, "thoughts": 0, "total": 0}
    prompt = int(getattr(um, "prompt_token_count", 0) or 0)
    output = int(getattr(um, "candidates_token_count", 0) or 0)
    thoughts = int(getattr(um, "thoughts_token_count", 0) or 0)
    total = int(getattr(um, "total_token_count", 0) or (prompt + output + thoughts))
    return {"prompt": prompt, "output": output, "thoughts": thoughts, "total": total}


def _add_usage(acc: dict[str, int], u: dict[str, int] | None) -> None:
    if not isinstance(u, dict):
        return
    for key in ("prompt", "output", "thoughts", "total"):
        acc[key] = int(acc.get(key) or 0) + int(u.get(key) or 0)


def is_spend_cap_error(exc_or_msg: Any) -> bool:
    s = str(exc_or_msg or "").lower()
    return ("monthly spending cap" in s) or ("spend cap" in s)


def _corrupt_clip_patch(reason: str = "Corrupt or empty video (0 bytes)") -> dict[str, Any]:
    return {
        "stage1b_status": "done",
        "stage2_status": "done",
        "is_lift": False,
        "ex_id": "other",
        "ex_name_guess": "Corrupt / empty",
        "equip": "other",
        "venue": "unknown",
        "verdict": "NOT_A_LIFT",
        "triage_status": "corrupt",
        "set_count": 0,
        "sets": [],
        "start_sec": None,
        "end_sec": None,
        "estimated_reps": None,
        "confidence": 1.0,
        "reason": reason,
    }


def generate_contact_strip(video_path: Path, out_jpg: Path) -> bool:
    """Generate a 5-frame horizontal JPEG contact strip (8/28/50/72/92%, 320px tall)."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return False
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        if fps <= 1.0 or fps > 120.0:
            fps = 30.0
        nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        dur = nf / fps if fps > 0 else 0.0
        if dur <= 0.0:
            return False
        tiles: list[np.ndarray] = []
        for frac in (0.08, 0.28, 0.50, 0.72, 0.92):
            t = max(0.0, min(max(0.0, dur - 0.05), dur * frac))
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            h, w = frame.shape[:2]
            scale = 320.0 / max(1, h)
            tw = max(2, int(w * scale))
            tile = cv2.resize(frame, (tw, 320), interpolation=cv2.INTER_AREA)
            cv2.rectangle(tile, (0, 0), (min(tw, 78), 26), (10, 14, 22), -1)
            cv2.putText(tile, f"{t:.1f}s", (6, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (240, 248, 255), 1, cv2.LINE_AA)
            tiles.append(tile)
        if not tiles:
            return False
        # Normalize tile widths to max(tile width) so hstack never fails on aspect jitter
        max_w = max(t.shape[1] for t in tiles)
        norm_tiles: list[np.ndarray] = []
        for t in tiles:
            if t.shape[1] != max_w:
                t = cv2.copyMakeBorder(t, 0, 0, 0, max_w - t.shape[1], cv2.BORDER_CONSTANT, value=(12, 17, 26))
            norm_tiles.append(t)
        strip = np.hstack(norm_tiles)
        out_jpg.parent.mkdir(parents=True, exist_ok=True)
        return bool(cv2.imwrite(str(out_jpg), strip, [cv2.IMWRITE_JPEG_QUALITY, 80]))
    finally:
        cap.release()


def prep_local_assets(
    root: Path = DEFAULT_LEGACY_ROOT,
    progress_cb: Callable[[str], None] | None = None,
    workers: int = 4,
) -> dict[str, Any]:
    """Generate poster thumbs + 5-frame strips locally (0 API calls), mark 0-byte corrupt clips,
    and reset transient Stage 2 spend-cap errors back to ``pending``.
    """
    ltp.ensure_legacy_dirs(root)
    doc = ltp.load_manifest(root)
    thumbs_ok = 0
    strips_ok = 0
    corrupt_marked = 0
    errors_reset = 0

    keys = sorted(doc["clips"].keys(), key=lambda k: doc["clips"][k].get("captured_ms") or 0)
    work_items: list[tuple[str, Path]] = []
    dirty = 0
    pending_patches: dict[str, dict[str, Any]] = {}
    pending_pops: dict[str, list[str]] = {}
    for k in keys:
        c = doc["clips"][k]
        if c.get("stage2_status") == "error":
            c["stage2_status"] = "pending"
            c.pop("stage2_error", None)
            pending_patches.setdefault(k, {})["stage2_status"] = "pending"
            pending_pops.setdefault(k, []).append("stage2_error")
            errors_reset += 1
        src = Path(str(c.get("raw_path") or ""))
        size = int(c.get("bytes") or 0)
        if not src.exists():
            continue
        if size <= 0:
            size = src.stat().st_size
            c["bytes"] = size
            pending_patches.setdefault(k, {})["bytes"] = size
        dur = float(c.get("duration_sec") or 0.0)
        if size <= 0 or dur <= 0.0:
            cpatch = _corrupt_clip_patch(f"Corrupt or empty video ({size} bytes)")
            c.update(cpatch)
            pending_patches.setdefault(k, {}).update(cpatch)
            corrupt_marked += 1
            continue
        thumb_p = root / "crops" / f"{k}_thumb.jpg"
        strip_p = root / "crops" / f"{k}_strip.jpg"
        if thumb_p.exists():
            c["thumb_rel"] = f"crops/{thumb_p.name}"
            pending_patches.setdefault(k, {})["thumb_rel"] = f"crops/{thumb_p.name}"
        if strip_p.exists():
            c["strip_rel"] = f"crops/{strip_p.name}"
            pending_patches.setdefault(k, {})["strip_rel"] = f"crops/{strip_p.name}"
        if not (thumb_p.exists() and strip_p.exists()):
            work_items.append((k, src))

    def _do_one(item: tuple[str, Path]) -> tuple[str, bool, bool, bool, bool]:
        k, src = item
        t_new = False
        s_new = False
        thumb_p = root / "crops" / f"{k}_thumb.jpg"
        if not thumb_p.exists():
            t_new = bool(generate_poster_thumb(src, thumb_p))
        strip_p = root / "crops" / f"{k}_strip.jpg"
        if not strip_p.exists():
            s_new = bool(generate_contact_strip(src, strip_p))
        return k, t_new, s_new, thumb_p.exists(), strip_p.exists()

    if work_items:
        done = 0
        t0 = time.time()
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            for k, t_new, s_new, t_has, s_has in ex.map(_do_one, work_items):
                c = doc["clips"][k]
                if t_new:
                    thumbs_ok += 1
                if s_new:
                    strips_ok += 1
                if t_has:
                    c["thumb_rel"] = f"crops/{k}_thumb.jpg"
                    pending_patches.setdefault(k, {})["thumb_rel"] = f"crops/{k}_thumb.jpg"
                if s_has:
                    c["strip_rel"] = f"crops/{k}_strip.jpg"
                    pending_patches.setdefault(k, {})["strip_rel"] = f"crops/{k}_strip.jpg"
                done += 1
                dirty += 1
                if dirty >= 25:
                    _commit_clip_patches(doc, pending_patches, root, pops=pending_pops)
                    pending_patches.clear()
                    pending_pops.clear()
                    dirty = 0
                if progress_cb and (done == 1 or done % 25 == 0 or done == len(work_items)):
                    elapsed = time.time() - t0
                    eta = (elapsed / done) * (len(work_items) - done) if done else 0
                    progress_cb(
                        f"[Prep {done}/{len(work_items)}] thumbs_new={thumbs_ok} strips_new={strips_ok} "
                        f"corrupt={corrupt_marked} | ETA {eta:.0f}s"
                    )

    if pending_patches or pending_pops:
        _commit_clip_patches(doc, pending_patches, root, pops=pending_pops)
    return {
        "total": len(keys),
        "thumbs_created": thumbs_ok,
        "strips_created": strips_ok,
        "corrupt_marked": corrupt_marked,
        "errors_reset": errors_reset,
    }


# ---------------------------------------------------------------------------
# Stage 1b: Recall-First 5-Frame Contact-Strip Triage (gemini-flash-latest LOW)
# ---------------------------------------------------------------------------

STAGE1B_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "candidate_lift": {"type": "boolean"},
        "reason": {"type": "string"},
    },
    "required": ["candidate_lift", "reason"],
}

STAGE1B_SYSTEM = """You are performing fast, RECALL-FIRST triage on a 5-frame horizontal contact strip from a phone camera roll.
Return `candidate_lift=true` if there is ANY chance the video shows a gym, home gym, weights, barbell, dumbbell, Smith machine, cable stack, bench, power rack, pull-up bar, resistance machine, or a person lifting/exercising against resistance.
Return `candidate_lift=false` ONLY when it is unmistakably NOT resistance training (e.g. family/kids, dog, food, driving, outdoors/beach, construction site, pure screen recording, pure cardio bike/treadmill with no lifting).
When in doubt, return `candidate_lift=true`. Keep `reason` <= 100 chars."""


def run_stage1b_for_clip(
    client: Any,
    clip: dict[str, Any],
    root: Path = DEFAULT_LEGACY_ROOT,
    *,
    stop_event: threading.Event | None = None,
) -> dict[str, Any]:
    from google.genai import types  # type: ignore

    if stop_event is not None and stop_event.is_set():
        return {"stage1b_status": "pending", "aborted": True}

    src = Path(str(clip.get("raw_path") or ""))
    size = int(clip.get("bytes") or (src.stat().st_size if src.exists() else 0))
    dur = float(clip.get("duration_sec") or 0.0)
    if size <= 0 or dur <= 0.0:
        return _corrupt_clip_patch(f"Corrupt or empty video ({size} bytes)")
    if not src.exists():
        return {"stage1b_status": "error", "stage1b_error": "raw_file_missing"}

    strip_p = root / "crops" / f"{clip['clip_id']}_strip.jpg"
    if not strip_p.exists():
        if not generate_contact_strip(src, strip_p):
            return _corrupt_clip_patch("Could not decode video frames")

    cfg_kwargs: dict[str, Any] = {
        "system_instruction": STAGE1B_SYSTEM,
        "temperature": 0.0,
        "response_mime_type": "application/json",
        "response_schema": STAGE1B_SCHEMA,
    }
    if hasattr(types, "ThinkingConfig") and hasattr(types, "ThinkingLevel"):
        cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)

    part = types.Part.from_bytes(data=strip_p.read_bytes(), mime_type="image/jpeg")
    prompt = f"Filename: {clip.get('original_name')} | Duration: {dur:.1f}s. Could this show resistance training/lifting?"

    last_exc: Exception | None = None
    for attempt in range(2):
        if stop_event is not None and stop_event.is_set():
            return {"stage1b_status": "pending", "aborted": True}
        try:
            resp = client.models.generate_content(
                model=STAGE2_MODEL,
                contents=[part, prompt],
                config=types.GenerateContentConfig(**cfg_kwargs),
            )
            data = json.loads((resp.text or "").strip())
            usage = _extract_usage(resp)
            cand = bool(data.get("candidate_lift"))
            reason = str(data.get("reason") or "").replace("\n", " ").strip()[:100]
            if not cand:
                return {
                    "stage1b_status": "done",
                    "stage1b_candidate": False,
                    "stage2_status": "done",
                    "is_lift": False,
                    "ex_id": "other",
                    "ex_name_guess": "Non-Lift",
                    "equip": "other",
                    "venue": "unknown",
                    "verdict": "NOT_A_LIFT",
                    "triage_status": "non_lift",
                    "set_count": 0,
                    "sets": [],
                    "start_sec": None,
                    "end_sec": None,
                    "estimated_reps": None,
                    "strip_rel": f"crops/{strip_p.name}",
                    "reason": f"[1b] {reason}",
                    "usage_stage1b": usage,
                }
            return {
                "stage1b_status": "done",
                "stage1b_candidate": True,
                "strip_rel": f"crops/{strip_p.name}",
                "stage1b_reason": reason,
                "usage_stage1b": usage,
            }
        except Exception as exc:
            if is_spend_cap_error(exc):
                return {"stage1b_status": "pending", "spend_cap_hit": True, "spend_cap_error": str(exc)[:240]}
            last_exc = exc
            time.sleep(2.0 * (attempt + 1))
    return {"stage1b_status": "error", "stage1b_error": str(last_exc)[:240]}


def _parse_stage2_response_dict(
    data: dict[str, Any],
    *,
    dur: float,
    ex_id_set: set[str],
    usage: dict[str, int],
    model_version: str | None = None,
    thumb_rel: str | None = None,
    video_kb: float = 0.0,
    used_fps: float = 4.0,
) -> dict[str, Any]:
    is_owner = bool(data.get("is_owner", True))
    is_lift = bool(data.get("is_lift")) and is_owner
    ex_id = str(data.get("ex_id") or "other").strip()
    if ex_id == "rack-pull":
        ex_id = "deadlift"
    if ex_id not in ex_id_set or not is_lift:
        ex_id = "other"
    verdict = str(data.get("verdict") or "NEEDS_HUMAN_REVIEW").upper().strip()
    if verdict not in VALID_VERDICTS:
        verdict = "NEEDS_HUMAN_REVIEW"
    if not is_lift:
        verdict = "NOT_A_LIFT"
    equip = str(data.get("equip") or "other").lower().strip()
    if equip not in VALID_EQUIPS:
        equip = "other"
    venue = str(data.get("venue") or "unknown").lower().strip()
    if venue not in VALID_VENUES:
        venue = "unknown"

    s_clamped, e_clamped, was_clamped = gvr.clamp_trim_bounds(data.get("start_sec"), data.get("end_sec"), dur)
    clean_sets = []
    for st in data.get("sets") or []:
        ss, ee, _ = gvr.clamp_trim_bounds(st.get("start_sec"), st.get("end_sec"), dur)
        if ss is not None and ee is not None:
            clean_sets.append({"start_sec": ss, "end_sec": ee, "reps": st.get("reps")})

    est_reps = data.get("estimated_reps")
    if est_reps is not None:
        try:
            est_reps = int(est_reps)
        except (TypeError, ValueError):
            est_reps = None
    if not is_lift:
        est_reps = None

    reason = str(data.get("reason") or "").replace("\n", " ").strip()[:160]
    if not is_owner and not reason.lower().startswith("[not owner]"):
        reason = f"[Not Owner] {reason}"[:160]

    return {
        "stage2_status": "done",
        "stage2_model": STAGE2_MODEL,
        "stage2_model_version": model_version,
        "duration_sec": round(dur, 3),
        "is_owner": is_owner,
        "is_lift": is_lift,
        "triage_status": "lift" if is_lift else ("not_owner" if not is_owner else "non_lift"),
        "ex_id": ex_id,
        "ex_name_guess": str(data.get("ex_name_guess") or ex_id) if is_lift else ("Not Dave" if not is_owner else "Non-Lift"),
        "equip": equip if is_lift else "other",
        "venue": venue,
        "verdict": verdict,
        "set_count": int(data.get("set_count") or (1 if is_lift else 0)) if is_lift else 0,
        "sets": clean_sets if is_lift else [],
        "start_sec": s_clamped if is_lift else None,
        "end_sec": e_clamped if is_lift else None,
        "raw_bounds_clamped": bool(was_clamped),
        "estimated_reps": est_reps,
        "confidence": round(max(0.0, min(1.0, float(data.get("confidence") or 0.0))), 3),
        "reason": reason,
        "thumb_rel": thumb_rel,
        "video_kb": round(float(video_kb), 1),
        "sampled_fps": used_fps,
        "usage_stage2": usage,
    }


def run_stage2_for_clip(
    client: Any,
    clip: dict[str, Any],
    exercises: list[dict[str, Any]],
    ex_id_set: set[str],
    root: Path = DEFAULT_LEGACY_ROOT,
    *,
    stop_event: threading.Event | None = None,
    media_res: str = "low",
    thinking: str = "medium",
    video_quality: str = "short480_4fps",
    owner_ref_path: Path | None = OWNER_REF_SHEET_PATH,
) -> dict[str, Any]:
    from google.genai import types  # type: ignore

    if stop_event is not None and stop_event.is_set():
        return {"stage2_status": "pending", "aborted": True}

    src = Path(str(clip["raw_path"]))
    if not src.exists():
        return {"stage2_status": "error", "stage2_error": "raw_file_missing"}

    size = int(clip.get("bytes") or src.stat().st_size)
    dur = float(clip.get("duration_sec") or 0.0)
    if size <= 0 or (dur <= 0.0 and gvr.probe_duration(src) <= 0.0):
        return _corrupt_clip_patch(f"Corrupt or empty video ({size} bytes)")
    if dur <= 0.0:
        dur = gvr.probe_duration(src)
    if dur < 1.2:
        return {
            "stage2_status": "done",
            "is_owner": True,
            "is_lift": False,
            "ex_id": "other",
            "ex_name_guess": "Too short",
            "equip": "other",
            "venue": "unknown",
            "verdict": "NOT_A_LIFT",
            "set_count": 0,
            "sets": [],
            "start_sec": None,
            "end_sec": None,
            "estimated_reps": None,
            "confidence": 0.99,
            "reason": f"Clip shorter than 1.2s ({dur:.2f}s)",
        }

    # Always generate poster thumb first
    thumb_path = root / "crops" / f"{clip['clip_id']}_thumb.jpg"
    if not thumb_path.exists():
        generate_poster_thumb(src, thumb_path)

    with tempfile.TemporaryDirectory(prefix="armory_leg_s2_") as td:
        dst = Path(td) / f"{src.stem}_s2.mp4"
        try:
            mp4_bytes, used_fps, used_h = gvr.compress_video_for_referee(src, dst, dur, quality=video_quality)
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError, OSError) as exc:
            return {"stage2_status": "error", "stage2_error": f"ffmpeg_transcode_failed: {type(exc).__name__}: {str(exc)[:180]}"}

    if hasattr(types, "VideoMetadata"):
        try:
            part = types.Part(
                inline_data=types.Blob(data=mp4_bytes, mime_type="video/mp4"),
                video_metadata=types.VideoMetadata(fps=used_fps),
            )
        except Exception:
            part = types.Part.from_bytes(data=mp4_bytes, mime_type="video/mp4")
    else:
        part = types.Part.from_bytes(data=mp4_bytes, mime_type="video/mp4")

    contents: list[Any] = []
    if owner_ref_path is not None and owner_ref_path.exists():
        contents.append("REFERENCE OWNER (Dave — verify `is_owner=true` ONLY if the lifter matches Dave or is in his home gym):")
        contents.append(types.Part.from_bytes(data=owner_ref_path.read_bytes(), mime_type="image/jpeg"))
    contents.append(part)

    sys_inst = STAGE2_SYSTEM_BASE + _compact_library_prompt_block(exercises)
    prompt = (
        f"Filename: {clip.get('original_name')}\n"
        f"Date: {clip.get('date')}\n"
        f"Video duration: {dur:.2f}s (sampled at {used_fps:g} fps, short-edge {used_h}p)\n"
        "Watch the entire clip from 0.0s to the end and classify it."
    )
    contents.append(prompt)

    cfg_kwargs: dict[str, Any] = {
        "system_instruction": sys_inst,
        "temperature": 0.0,
        "response_mime_type": "application/json",
        "response_schema": STAGE2_SCHEMA,
    }
    mr = _resolve_media_res_enum(types, media_res)
    if mr is not None:
        cfg_kwargs["media_resolution"] = mr
    th = _resolve_thinking_enum(types, thinking)
    if th is not None and hasattr(types, "ThinkingConfig"):
        cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=th)

    last_exc: Exception | None = None
    for attempt in range(3):
        if stop_event is not None and stop_event.is_set():
            return {"stage2_status": "pending", "aborted": True}
        try:
            resp = client.models.generate_content(
                model=STAGE2_MODEL,
                contents=contents,
                config=types.GenerateContentConfig(**cfg_kwargs),
            )
            data = json.loads((resp.text or "").strip())
            usage = _extract_usage(resp)
            patch = _parse_stage2_response_dict(
                data,
                dur=dur,
                ex_id_set=ex_id_set,
                usage=usage,
                model_version=getattr(resp, "model_version", None),
                thumb_rel=f"crops/{thumb_path.name}" if thumb_path.exists() else None,
                video_kb=len(mp4_bytes) / 1024.0,
                used_fps=used_fps,
            )
            if patch.get("is_lift") and patch.get("start_sec") is not None and patch.get("end_sec") is not None:
                try:
                    try:
                        from . import legacy_rep_verifier as _lrv
                    except ImportError:
                        import legacy_rep_verifier as _lrv  # type: ignore
                    ref = _lrv.refine_legacy_deadlift_trim_bounds(
                        raw_path,
                        ex_id=str(patch.get("ex_id") or ""),
                        start_sec=float(patch["start_sec"]),
                        end_sec=float(patch["end_sec"]),
                        duration_sec=dur,
                    )
                    if ref.get("method") not in ("not_deadlift", "no_raw"):
                        patch["stage2_raw_start_sec"] = round(float(patch["start_sec"]), 2)
                        patch["gpu_trim_refined"] = True
                        patch["gpu_trim_method"] = ref.get("method")
                        if ref.get("refined"):
                            patch["start_sec"] = ref["start_sec"]
                            patch["end_sec"] = ref["end_sec"]
                        if "break_sec" in ref:
                            patch["gpu_trim_break_sec"] = ref["break_sec"]
                except Exception:
                    pass
            record_legacy_usage(root, stage="stage2", model=STAGE2_MODEL, clip_id=str(clip.get("clip_id")), usage=usage, batch=False)
            return patch
        except Exception as exc:
            if is_spend_cap_error(exc):
                return {"stage2_status": "pending", "spend_cap_hit": True, "spend_cap_error": str(exc)[:240]}
            last_exc = exc
            time.sleep(min(10.0, 2.0 * (attempt + 1)))
    return {"stage2_status": "error", "stage2_error": str(last_exc)[:240]}


# ---------------------------------------------------------------------------
# Stage 3: Multi-Frame Plate/DB/Stack Reader (gemini-pro-latest HIGH)
# ---------------------------------------------------------------------------

STAGE3_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "estimated_total_lb": {"type": "number", "nullable": True},
        "bar_tare_lb": {"type": "number", "nullable": True},
        "plates_per_side_lb": {"type": "array", "items": {"type": "number"}},
        "per_hand_lb": {"type": "number", "nullable": True},
        "visibility": {"type": "string", "enum": list(VALID_VISIBILITY)},
        "venue_check": {"type": "string", "enum": list(VALID_VENUES)},
        "confidence": {"type": "number"},
        "reason": {"type": "string"},
    },
    "required": [
        "estimated_total_lb",
        "bar_tare_lb",
        "plates_per_side_lb",
        "per_hand_lb",
        "visibility",
        "venue_check",
        "confidence",
        "reason",
    ],
}

STAGE3_SYSTEM = """You are reading the exact loaded weight in a home-gym lifting video.
Target image input formats:
- Primary (`sleeve_plus_frame`):
  * `TARGET FULL-FRAME CONTEXT`: full-resolution frame of the lift — use it to identify WHICH bar is being lifted, verify bar type/venue, and ignore wall- or rack-mounted storage plates.
  * `TARGET CLOSE-UP SLEEVE CROP`: tight full-resolution crop of the active loaded barbell sleeve — count plates from this sharp crop.
- Fallback (`sheet`): multi-panel inspection sheet (full-body context + sleeve zooms) for dumbbells or un-cropped lifts.

Plate counting rules (CRITICAL):
- Ignore any plates hanging on the wall, rack pegs, or background; count ONLY plates physically mounted on the active chrome barbell sleeve.
- Count every distinct plate rim from the inner bar shoulder outward to the collar/clip. Watch carefully for thin black 5 lb plates sitting flush against the orange/black collar and for flush-stacked identical 45 lb rims.
- If the camera is dead-on 90° straight into the outer plate face (`end-on`) so inner plates are hidden behind it, do NOT guess with high confidence — set `visibility="partial"` (or `"occluded"`), keep `confidence <= 0.65`, and state the straight-on camera angle in `reason`.

Dave's home-gym plate inventory (CRITICAL):
- Standard Olympic barbell empty bar = 45 lb.
- Stepped-diameter black/grey iron plates (each denomination is visibly smaller!):
  * 45 lb = LARGEST full-size plate
  * 25 lb = clearly smaller step down from 45
  * 10 lb = small plate
  * 5 lb = very small plate
  * NO 35 lb plates exist in Dave's home gym! Do NOT guess 35 lb plates at home.
- Note: Dave owns 2 slightly different-style pairs of 10 lb plates and 2 slightly different-style pairs of 5 lb plates (slight rim/lip/finish differences), BUT their outer diameters strictly preserve 45 > 25 > 10 > 5 — judge by stepped outer diameter, not matching rim style.
- Fractional micro-plates:
  * 2.5 lb = BRIGHT GREEN (or tiny iron on older pre-upgrade clips)
  * 1.25 lb = WHITE (only ever white!)
- Assume symmetric barbell loading: `total = bar_tare_lb + 2 * sum(plates_per_side_lb)`.
- For dumbbells: report the weight of ONE dumbbell in `estimated_total_lb` and `per_hand_lb` (standard 5–100 lb increments).
- For bodyweight exercises (pull-up/chin-up/dip with no added belt weight): `estimated_total_lb = 0`.
- For cables / machines: read the pin position / stack number if visible; otherwise null with `visibility="occluded"`.
- If the scene is clearly a commercial gym or powerlifting competition meet (not Dave's home gym), set `venue_check="commercial"`.
- USAPL / IPF powerlifting meet calibrated kg plates: Red=25 kg, Blue=20 kg, Yellow=15 kg, Green=10 kg, White=5 kg, Black=2.5 kg, Silver=1.25 kg; competition bar = 20 kg + 2.5 kg collars each side (total collars = 5 kg, base = 25 kg). Convert to lb via `round(total_kg * 2.20462 * 2) / 2` and state the exact kg stack in `reason`.
- Smith machine empty bar at Dave's home gym = 50 lb tare (D088).

If labeled reference images from Dave's own gym are provided first, match plate diameters, thicknesses, and colors strictly against those references.
Return strictly JSON matching the schema. Keep `reason` <= 160 chars."""


def _resolve_stage3_images(
    clip: dict[str, Any],
    root: Path = DEFAULT_LEGACY_ROOT,
    *,
    force_sheet: bool = False,
) -> dict[str, Any]:
    """Select best Stage 3 image inputs: manual_crop > sleeve_crop (+ frame) > multi-panel sheet."""
    cid = str(clip.get("clip_id") or "")
    equip = str(clip.get("equip") or "other").lower().strip()

    for rel_key in ("manual_crop_rel", "sleeve_crop_rel"):
        rel = str(clip.get(rel_key) or "").strip()
        if not rel:
            continue
        p = root / rel
        if p.exists():
            ctx_rel = str(clip.get("frame_rel") or f"crops/{cid}_frame.jpg").strip()
            ctx_p = root / ctx_rel
            return {
                "ok": True,
                "mode": "sleeve_plus_frame",
                "primary_path": p,
                "primary_rel": rel,
                "context_path": ctx_p if ctx_p.exists() else None,
            }

    sheet_path = root / "crops" / f"{cid}_plates.jpg"
    if force_sheet or not sheet_path.exists():
        raw_str = str(clip.get("raw_path") or "")
        src = Path(raw_str) if raw_str else None
        if not src or not src.exists():
            return {"ok": False, "error": "raw_file_missing"}
        dur = float(clip.get("duration_sec") or gvr.probe_duration(src))
        s_sec = float(clip["start_sec"]) if clip.get("start_sec") is not None else 0.0
        e_sec = float(clip["end_sec"]) if clip.get("end_sec") is not None else dur
        info = build_plate_inspection_sheet(src, sheet_path, start_sec=s_sec, end_sec=e_sec, equip=equip)
        if not info.get("ok"):
            return {"ok": False, "error": str(info.get("error") or "sheet_failed")}
    return {
        "ok": True,
        "mode": "sheet",
        "primary_path": sheet_path,
        "primary_rel": f"crops/{sheet_path.name}",
        "context_path": None,
    }


def _parse_stage3_response_dict(
    data: dict[str, Any],
    *,
    equip: str,
    venue: str,
    sheet_rel: str,
    refs_used: int,
    usage: dict[str, int],
    model_version: str | None = None,
) -> dict[str, Any]:
    vcheck = str(data.get("venue_check") or venue).lower().strip()
    if vcheck not in VALID_VENUES:
        vcheck = venue
    eff_venue = vcheck if vcheck != "unknown" else venue

    plates_raw = data.get("plates_per_side_lb") or []
    bar_tare = data.get("bar_tare_lb")
    solver = solve_home_gym_plates(plates_raw, bar_tare, equip, eff_venue)
    eff_tare = solver.get("effective_bar_tare_lb", bar_tare)

    est_total = data.get("estimated_total_lb")
    if equip in ("bb", "smith") and solver.get("solver_applied") and solver.get("solver_valid") and solver.get("computed_total_lb") is not None:
        est_total = solver["computed_total_lb"]

    vis = str(data.get("visibility") or "partial").lower().strip()
    if vis not in VALID_VISIBILITY:
        vis = "partial"

    return {
        "stage3_status": "done",
        "stage3_model": STAGE3_MODEL,
        "stage3_model_version": model_version,
        "refs_used": int(refs_used),
        "venue": eff_venue,
        "estimated_total_lb": round(float(est_total), 2) if est_total is not None else None,
        "bar_tare_lb": round(float(eff_tare), 2) if eff_tare is not None else None,
        "plates_per_side_lb": solver["normalized_plates_per_side_lb"],
        "per_hand_lb": round(float(data["per_hand_lb"]), 2) if data.get("per_hand_lb") is not None else None,
        "plate_visibility": vis,
        "plate_confidence": round(max(0.0, min(1.0, float(data.get("confidence") or 0.0))), 3),
        "plate_reason": str(data.get("reason") or "").replace("\n", " ").strip()[:160],
        "plate_crop_rel": sheet_rel,
        "plate_math_str": format_plate_math_str(solver["normalized_plates_per_side_lb"], eff_tare, est_total, equip=equip),
        "solver_valid": bool(solver["solver_valid"]),
        "solver_notes": str(solver.get("notes") or ""),
        "solver_suggestions_lb": solver.get("suggestions_lb") or [],
        "needs_verify": bool(solver.get("needs_verify") or vis != "clear" or float(data.get("confidence") or 0.0) < 0.78),
        "usage_stage3": usage,
    }


def run_stage3_for_clip(
    client: Any,
    clip: dict[str, Any],
    root: Path = DEFAULT_LEGACY_ROOT,
    *,
    force_sheet: bool = False,
    stop_event: threading.Event | None = None,
    thinking: str = "high",
    same_day_context: str = "",
    all_equip: bool = False,
) -> dict[str, Any]:
    from google.genai import types  # type: ignore

    if stop_event is not None and stop_event.is_set():
        return {"stage3_status": "pending", "aborted": True}

    if not clip.get("is_lift"):
        return {"stage3_status": "skipped_non_lift"}

    equip = str(clip.get("equip") or "other").lower().strip()
    if not all_equip:
        if equip == "bw":
            return {
                "stage3_status": "done",
                "estimated_total_lb": 0.0,
                "bar_tare_lb": 0.0,
                "plates_per_side_lb": [],
                "per_hand_lb": None,
                "plate_visibility": "not_applicable",
                "plate_confidence": 0.99,
                "plate_math_str": "0 lb (BW)",
                "solver_valid": True,
                "needs_verify": False,
                "plate_reason": "Bodyweight exercise (0 lb added load)",
            }
        if equip not in ("bb", "smith", "db"):
            return {
                "stage3_status": "skipped_non_plate",
                "plate_visibility": "not_applicable",
                "needs_verify": True,
                "plate_reason": f"Skipped plate AI for {equip} (enter stack weight in UI)",
            }

    img_info = _resolve_stage3_images(clip, root, force_sheet=force_sheet)
    if not img_info.get("ok"):
        return {"stage3_status": "error", "stage3_error": str(img_info.get("error") or "image_failed")}

    venue = str(clip.get("venue") or "unknown")
    ex_name = str(clip.get("ex_name_guess") or clip.get("ex_id") or "Lift")
    clip_id = str(clip.get("clip_id") or "")

    contents: list[Any] = []
    # Optional few-shot labeled reference bank (strictly exclude target clip itself)
    refs = pick_few_shot_refs(load_plate_refs(root), equip=equip, limit=4, exclude_clip_id=clip_id)
    if refs:
        contents.append("Labeled reference images from Dave's own home gym (match these exact plate sizes/colors):")
        for idx, ref in enumerate(refs, 1):
            rp = Path(str(ref["image_path"]))
            contents.append(types.Part.from_bytes(data=rp.read_bytes(), mime_type="image/jpeg"))
            lbl = f"REF {idx}: {ref.get('ex_name', ref.get('equip', ''))} — {ref.get('weight_lb')} lb"
            if ref.get("plates_per_side_lb"):
                lbl += f" (per side: {ref['plates_per_side_lb']})"
            contents.append(lbl)

    if img_info["mode"] == "sleeve_plus_frame":
        ctx_path = img_info.get("context_path")
        if ctx_path is not None and Path(ctx_path).exists():
            contents.append("TARGET FULL-FRAME CONTEXT (use to identify the active bar, venue, and ignore wall-mounted storage plates):")
            contents.append(types.Part.from_bytes(data=Path(ctx_path).read_bytes(), mime_type="image/jpeg"))
        contents.append("TARGET CLOSE-UP SLEEVE CROP (count ONLY plates slid onto this active chrome barbell sleeve; ignore wall/rack plates):")
        contents.append(types.Part.from_bytes(data=Path(img_info["primary_path"]).read_bytes(), mime_type="image/jpeg"))
    else:
        contents.append("TARGET CLIP TO READ:")
        contents.append(types.Part.from_bytes(data=Path(img_info["primary_path"]).read_bytes(), mime_type="image/jpeg"))
    prompt_txt = (
        f"Exercise: {ex_name} (equip={equip})\n"
        f"Date: {clip.get('date')}\n"
        f"Prior venue guess: {venue}\n"
    )
    if same_day_context:
        prompt_txt += f"Earlier sets from this same workout date (for progression context):\n{same_day_context}\n"
    prompt_txt += "Count plates carefully on BOTH sides (or read DB/stack/BW load) and return exact JSON."
    contents.append(prompt_txt)

    cfg_kwargs: dict[str, Any] = {
        "system_instruction": STAGE3_SYSTEM,
        "temperature": 0.0,
        "response_mime_type": "application/json",
        "response_schema": STAGE3_SCHEMA,
    }
    if hasattr(types, "MediaResolution"):
        cfg_kwargs["media_resolution"] = types.MediaResolution.MEDIA_RESOLUTION_HIGH
    th = _resolve_thinking_enum(types, thinking)
    if th is not None and hasattr(types, "ThinkingConfig"):
        cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=th)

    last_exc: Exception | None = None
    for attempt in range(3):
        if stop_event is not None and stop_event.is_set():
            return {"stage3_status": "pending", "aborted": True}
        try:
            resp = client.models.generate_content(
                model=STAGE3_MODEL,
                contents=contents,
                config=types.GenerateContentConfig(**cfg_kwargs),
            )
            data = json.loads((resp.text or "").strip())
            usage = _extract_usage(resp)
            patch = _parse_stage3_response_dict(
                data,
                equip=equip,
                venue=venue,
                sheet_rel=str(img_info["primary_rel"]),
                refs_used=len(refs),
                usage=usage,
                model_version=getattr(resp, "model_version", None),
            )
            patch["stage3_image_mode"] = str(img_info["mode"])
            record_legacy_usage(root, stage="stage3", model=STAGE3_MODEL, clip_id=str(clip.get("clip_id")), usage=usage, batch=False)
            return patch
        except Exception as exc:
            if is_spend_cap_error(exc):
                return {"stage3_status": "pending", "spend_cap_hit": True, "spend_cap_error": str(exc)[:240]}
            last_exc = exc
            time.sleep(min(10.0, 2.0 * (attempt + 1)))
    return {"stage3_status": "error", "stage3_error": str(last_exc)[:240]}


# ---------------------------------------------------------------------------
# Non-Destructive Trimmer (preserves raw/ + audio + portrait orientation)
# ---------------------------------------------------------------------------

def _nvenc_available(ffmpeg_bin: str) -> bool:
    global _NVENC_AVAIL
    if _NVENC_AVAIL is not None:
        return _NVENC_AVAIL
    try:
        res = subprocess.run([ffmpeg_bin, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=10, check=False)
        _NVENC_AVAIL = "h264_nvenc" in (res.stdout or "")
    except Exception:
        _NVENC_AVAIL = False
    return _NVENC_AVAIL


_HDR_TONEMAP_VF = (
    "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
    "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p"
)


def _probe_video_color(path: Path) -> dict[str, str]:
    ffprobe = ltp.resolve_ffprobe()
    if not ffprobe or not path.exists():
        return {}
    try:
        res = subprocess.run(
            [
                ffprobe, "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=pix_fmt,color_transfer,color_primaries,codec_name",
                "-of", "json",
                str(path),
            ],
            capture_output=True, text=True, timeout=15, check=False,
        )
        if res.returncode != 0:
            return {}
        streams = (json.loads(res.stdout or "{}").get("streams") or [])
        if streams and isinstance(streams[0], dict):
            return {k: str(v or "") for k, v in streams[0].items()}
    except Exception:
        pass
    return {}


def _is_hdr_color_info(info: dict[str, str]) -> bool:
    pix_fmt = str(info.get("pix_fmt") or "").lower()
    trc = str(info.get("color_transfer") or "").lower()
    return ("10" in pix_fmt) or (trc in ("arib-std-b67", "smpte2084"))


def render_trimmed_clip(
    clip: dict[str, Any],
    start_sec: float | None,
    end_sec: float | None,
    root: Path = DEFAULT_LEGACY_ROOT,
) -> dict[str, Any]:
    """Render a non-destructive trimmed MP4 into ``trimmed/<YYYY-MM-DD>/`` (HDR tonemap safe)."""
    src = Path(str(clip["raw_path"]))
    if not src.exists():
        return {"ok": False, "error": "raw_file_missing"}
    dur = float(clip.get("duration_sec") or gvr.probe_duration(src))
    s = max(0.0, float(start_sec) if start_sec is not None else 0.0)
    e = min(dur, float(end_sec) if end_sec is not None else dur)
    if e <= s + 0.3:
        s, e = 0.0, dur

    day = str(clip.get("date") or "unknown")
    out_dir = root / "trimmed" / day
    out_dir.mkdir(parents=True, exist_ok=True)
    out_name = f"{clip['clip_id']}.mp4"
    out_path = out_dir / out_name
    tmp_path = out_dir / f".{clip['clip_id']}.tmp.mp4"

    ffmpeg_bin = gvr.resolve_ffmpeg()
    already_tight = (s <= 0.6) and ((dur - e) <= 0.6)
    color_info = _probe_video_color(src)
    is_hdr = _is_hdr_color_info(color_info)

    def _run_reencode(*, force_cpu: bool = False, use_colorspace_fallback: bool = False) -> tuple[subprocess.CompletedProcess[str], str]:
        use_nvenc = (not force_cpu) and _nvenc_available(ffmpeg_bin)
        vcodec = (
            ["-c:v", "h264_nvenc", "-preset", "p7", "-cq", "17", "-pix_fmt", "yuv420p"]
            if use_nvenc
            else ["-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p"]
        )
        hdr_args: list[str] = []
        if is_hdr:
            vf_str = (
                "colorspace=all=bt709:iall=bt2020:fast=1,format=yuv420p"
                if use_colorspace_fallback
                else _HDR_TONEMAP_VF
            )
            hdr_args = ["-vf", vf_str, "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
        cmd_re = [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{s:.3f}",
            "-i", str(src),
            "-t", f"{max(0.5, e - s):.3f}",
            *hdr_args,
            *vcodec,
            "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart",
            str(tmp_path),
        ]
        m = ("nvenc_hdr_reencode" if use_nvenc else "x264_hdr_reencode") if is_hdr else ("nvenc_reencode" if use_nvenc else "x264_reencode")
        if force_cpu:
            m = "x264_hdr_fallback" if is_hdr else "x264_fallback"
        return subprocess.run(cmd_re, capture_output=True, text=True, timeout=180, check=False), m

    if already_tight and src.suffix.lower() in (".mp4", ".mov") and not is_hdr:
        cmd = [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src),
            "-c", "copy",
            "-movflags", "+faststart",
            str(tmp_path),
        ]
        mode = "stream_copy"
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
        if res.returncode != 0:
            res, mode = _run_reencode(force_cpu=False)
    else:
        res, mode = _run_reencode(force_cpu=False)

    if res.returncode != 0 and "nvenc" in mode:
        res, mode = _run_reencode(force_cpu=True)
    if res.returncode != 0 and is_hdr:
        res, mode = _run_reencode(force_cpu=True, use_colorspace_fallback=True)

    if res.returncode != 0 or not tmp_path.exists():
        tmp_path.unlink(missing_ok=True)
        return {"ok": False, "error": (res.stderr or "ffmpeg_failed")[-240:]}

    os.replace(tmp_path, out_path)
    out_probe = ltp.probe_video_metadata(out_path)
    return {
        "ok": True,
        "mode": mode,
        "hdr_tonemapped": bool(is_hdr and "stream_copy" not in mode),
        "trimmed_path": str(out_path),
        "trimmed_rel": f"trimmed/{day}/{out_name}",
        "trimmed_duration_sec": out_probe["duration_sec"],
        "trimmed_bytes": out_path.stat().st_size,
        "trim_start_sec": round(s, 2),
        "trim_end_sec": round(e, 2),
    }


# ---------------------------------------------------------------------------
# Batch Runner
# ---------------------------------------------------------------------------

def _make_genai_client(root: Path = Path(r"S:\ArmoryCam"), timeout_ms: int = GEMINI_HTTP_TIMEOUT_MS) -> Any:
    from google import genai  # type: ignore
    from google.genai import types  # type: ignore
    api_key = gvt.resolve_gemini_api_key(root)
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=timeout_ms),
    )


def _commit_clip_patches(
    doc: dict[str, Any],
    patches: dict[str, dict[str, Any]],
    root: Path,
    *,
    pops: dict[str, list[str]] | None = None,
) -> None:
    """Apply per-clip patches to local ``doc`` and merge atomically into disk ``manifest.json``."""
    if not patches and not pops:
        return
    clips_mem = doc.setdefault("clips", {})
    for k, patch in patches.items():
        if k in clips_mem and isinstance(clips_mem[k], dict):
            clips_mem[k].update(patch)
    if pops:
        for k, keys_to_pop in pops.items():
            if k in clips_mem and isinstance(clips_mem[k], dict):
                for pk in keys_to_pop:
                    clips_mem[k].pop(pk, None)

    def _mutate(disk_doc: dict[str, Any]) -> None:
        disk_clips = disk_doc.setdefault("clips", {})
        for k, patch in patches.items():
            if k in disk_clips and isinstance(disk_clips[k], dict):
                disk_clips[k].update(patch)
        if pops:
            for k, keys_to_pop in pops.items():
                if k in disk_clips and isinstance(disk_clips[k], dict):
                    for pk in keys_to_pop:
                        disk_clips[k].pop(pk, None)

    ltp.update_manifest_atomic(_mutate, root)


# ---------------------------------------------------------------------------
# Local Sheet Prep, Queue Cleanup & Gemini Batch API (50% Off)
# ---------------------------------------------------------------------------

def extract_best_fullres_frame(
    video_path: Path,
    out_jpg: Path,
    *,
    start_sec: float = 0.0,
    end_sec: float | None = None,
) -> dict[str, Any]:
    """Sample 4 active-lift frames and save the sharpest one at full native resolution (no crop/YOLO)."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return {"ok": False, "error": f"cannot open video: {video_path.name}"}
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        dur = nf / fps if fps > 0 and nf > 0 else 0.0
        s = max(0.0, float(start_sec or 0.0))
        e = float(end_sec) if (end_sec is not None and float(end_sec) > s) else dur
        if dur > 0:
            s = min(s, max(0.0, dur - 0.1))
            e = min(max(e, s), dur)
        if e <= s:
            s, e = 0.0, dur
        fracs = (0.30, 0.45, 0.58, 0.72)
        best_frame: np.ndarray | None = None
        best_sharp = -1.0
        best_t = s
        span = max(0.0, e - s)
        for frac in fracs:
            t = s + span * frac if span > 0.05 else s
            if dur > 0:
                t = max(0.0, min(t, max(0.0, dur - 0.05)))
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            ok, frame = cap.read()
            if not ok or frame is None or frame.size == 0:
                continue
            sharp = _laplacian_sharpness(frame)
            if sharp > best_sharp:
                best_sharp = sharp
                best_frame = frame
                best_t = t
        if best_frame is None:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = cap.read()
            if not ok or frame is None or frame.size == 0:
                return {"ok": False, "error": "no decodable frames"}
            best_frame = frame
            best_t = 0.0
        out_jpg.parent.mkdir(parents=True, exist_ok=True)
        ok_enc, buf = cv2.imencode(".jpg", best_frame, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
        if not ok_enc:
            return {"ok": False, "error": "jpeg encode failed"}
        tmp = out_jpg.with_suffix(".tmp.jpg")
        tmp.write_bytes(buf.tobytes())
        tmp.replace(out_jpg)
        h, w = best_frame.shape[:2]
        return {
            "ok": True,
            "path": str(out_jpg),
            "width": int(w),
            "height": int(h),
            "time_sec": round(best_t, 2),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:200]}
    finally:
        cap.release()


def prep_fullres_frames(
    root: Path = DEFAULT_LEGACY_ROOT,
    workers: int = 6,
    force: bool = False,
    progress_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Extract one full-resolution active-lift frame (`crops/<id>_frame.jpg`) for every lift (0 API calls)."""
    ltp.ensure_legacy_dirs(root)
    doc = ltp.load_manifest(root)
    todo: list[tuple[str, dict[str, Any]]] = []
    backfill_patches: dict[str, dict[str, Any]] = {}
    for k, c in sorted(doc["clips"].items(), key=lambda kv: kv[1].get("captured_ms") or 0):
        if c.get("is_lift") is not True:
            continue
        frame_p = root / "crops" / f"{k}_frame.jpg"
        rel = f"crops/{k}_frame.jpg"
        if frame_p.exists() and not force:
            if c.get("frame_rel") != rel:
                backfill_patches[k] = {"frame_rel": rel}
            continue
        src = Path(str(c.get("raw_path") or ""))
        if src.exists():
            todo.append((k, dict(c)))

    if backfill_patches:
        _commit_clip_patches(doc, backfill_patches, root)

    created = 0
    failed = 0
    pending_patches: dict[str, dict[str, Any]] = {}
    failures: list[dict[str, str]] = []

    def _do(item: tuple[str, dict[str, Any]]) -> tuple[str, dict[str, Any]]:
        k, c = item
        src = Path(str(c["raw_path"]))
        dur = float(c.get("duration_sec") or 0.0)
        s = float(c["start_sec"]) if c.get("start_sec") is not None else 0.0
        e = float(c["end_sec"]) if c.get("end_sec") is not None else dur
        frame_p = root / "crops" / f"{k}_frame.jpg"
        info = extract_best_fullres_frame(src, frame_p, start_sec=s, end_sec=e)
        return k, info

    if todo:
        done = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            for k, info in ex.map(_do, todo):
                done += 1
                if info.get("ok"):
                    created += 1
                    pending_patches[k] = {"frame_rel": f"crops/{k}_frame.jpg"}
                else:
                    failed += 1
                    failures.append({"clip_id": k, "error": str(info.get("error") or "unknown")})
                if len(pending_patches) >= 25:
                    _commit_clip_patches(doc, pending_patches, root)
                    pending_patches.clear()
                if progress_cb and (done == 1 or done % 25 == 0 or done == len(todo)):
                    progress_cb(f"[Frames {done}/{len(todo)}] created={created} failed={failed}")
        if pending_patches:
            _commit_clip_patches(doc, pending_patches, root)

    return {
        "todo": len(todo),
        "backfilled": len(backfill_patches),
        "created": created,
        "failed": failed,
        "failures": failures[:10],
    }


SLEEVE_LOC_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "sleeve_visible": {"type": "BOOLEAN"},
        "box_2d": {
            "type": "ARRAY",
            "items": {"type": "INTEGER"},
            "description": "[ymin, xmin, ymax, xmax] normalized 0-1000 tightly enclosing the closest clearest loaded barbell sleeve and ALL loaded plates.",
        },
        "view": {"type": "STRING", "enum": ["side", "angled", "front", "occluded"]},
        "note": {"type": "STRING"},
    },
    "required": ["sleeve_visible", "box_2d", "view", "note"],
}

SLEEVE_LOC_SYSTEM = (
    "You are an expert computer-vision annotator for gym lifting photos. "
    "Find the SINGLE CLOSEST, CLEAREST loaded barbell sleeve showing the stack of weight plates. "
    "Return box_2d as [ymin, xmin, ymax, xmax] normalized 0..1000 tightly enclosing EVERY plate "
    "on that sleeve from the inner collar/sleeve stop to the outermost collar/sleeve tip. "
    "Do NOT crop only half the stack and do NOT include the opposite sleeve unless both are overlapped. "
    "Prefer whichever side is closer to the camera, larger, better lit, and unobstructed."
)


def crop_sleeve_from_box2d(
    frame_path: Path,
    box_2d: list[int] | tuple[int, ...],
    out_jpg: Path,
    pad_frac: float = 0.22,
) -> dict[str, Any]:
    """Crop a native-resolution padded sleeve JPEG (quality 94) from Gemini 0..1000 box_2d."""
    if not frame_path.exists():
        return {"ok": False, "error": "frame_missing"}
    if not isinstance(box_2d, (list, tuple)) or len(box_2d) != 4:
        return {"ok": False, "error": "invalid_box_2d"}
    img = cv2.imdecode(np.frombuffer(frame_path.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None or img.size == 0:
        return {"ok": False, "error": "decode_failed"}
    ih, iw = img.shape[:2]
    try:
        ymin, xmin, ymax, xmax = [max(0, min(1000, int(v))) for v in box_2d]
    except (TypeError, ValueError):
        return {"ok": False, "error": "non_numeric_box_2d"}
    if ymax <= ymin or xmax <= xmin:
        return {"ok": False, "error": "empty_box_2d"}

    x1 = int(round(xmin * iw / 1000.0))
    y1 = int(round(ymin * ih / 1000.0))
    x2 = int(round(xmax * iw / 1000.0))
    y2 = int(round(ymax * ih / 1000.0))
    bw = max(1, x2 - x1)
    bh = max(1, y2 - y1)
    px = int(round(bw * pad_frac))
    py = int(round(bh * pad_frac))
    x1 -= px
    x2 += px
    y1 -= py
    y2 += py

    min_w = min(240, iw)
    min_h = min(240, ih)
    if x2 - x1 < min_w:
        cx = (x1 + x2) // 2
        x1 = max(0, min(iw - min_w, cx - min_w // 2))
        x2 = x1 + min_w
    if y2 - y1 < min_h:
        cy = (y1 + y2) // 2
        y1 = max(0, min(ih - min_h, cy - min_h // 2))
        y2 = y1 + min_h

    x1 = max(0, min(iw - 1, x1))
    y1 = max(0, min(ih - 1, y1))
    x2 = max(x1 + 1, min(iw, x2))
    y2 = max(y1 + 1, min(ih, y2))

    crop = img[y1:y2, x1:x2]
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    ok_enc, buf = cv2.imencode(".jpg", crop, [int(cv2.IMWRITE_JPEG_QUALITY), 94])
    if not ok_enc:
        return {"ok": False, "error": "encode_failed"}
    tmp_p = out_jpg.with_suffix(".tmp.jpg")
    tmp_p.write_bytes(buf.tobytes())
    tmp_p.replace(out_jpg)
    return {
        "ok": True,
        "path": str(out_jpg),
        "width": int(crop.shape[1]),
        "height": int(crop.shape[0]),
        "px_box": [x1, y1, x2, y2],
    }


def _is_sbd_single_clip(c: dict[str, Any]) -> bool:
    ex = str(c.get("final_ex_id") or c.get("ex_id") or "").lower()
    if not any(tok in ex for tok in ("squat", "bench", "deadlift")):
        return False
    val = c.get("final_reps") if c.get("final_reps") is not None else c.get("estimated_reps")
    if val is None or val == "":
        return False
    try:
        return float(val) == 1.0
    except (TypeError, ValueError):
        return False


def prep_sleeve_crops(
    root: Path = DEFAULT_LEGACY_ROOT,
    workers: int = 6,
    sbd_singles_only: bool = False,
    clip_ids: set[str] | None = None,
    force: bool = False,
    max_usd: float = 1.0,
    progress_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Use Gemini Flash (MEDIUM res, LOW thinking) to auto-crop closest loaded barbell sleeves (no weight guess)."""
    ltp.ensure_legacy_dirs(root)
    doc = ltp.load_manifest(root)
    ex_map = {e["id"]: e["name"] for e in load_armory_library()}
    todo: list[tuple[str, dict[str, Any]]] = []
    backfill_patches: dict[str, dict[str, Any]] = {}

    for k, c in sorted(doc["clips"].items(), key=lambda kv: kv[1].get("captured_ms") or 0):
        if clip_ids is not None and k not in clip_ids:
            continue
        if c.get("is_lift") is not True or c.get("review_status") == "non_lift":
            continue
        if sbd_singles_only and (c.get("review_status") == "approved" or not _is_sbd_single_clip(c)):
            continue
        sleeve_p = root / "crops" / f"{k}_sleeve.jpg"
        sleeve_rel = f"crops/{k}_sleeve.jpg"
        if sleeve_p.exists() and not force:
            if c.get("sleeve_crop_rel") != sleeve_rel:
                backfill_patches[k] = {"sleeve_crop_rel": sleeve_rel}
            continue
        frame_p = root / str(c.get("frame_rel") or f"crops/{k}_frame.jpg")
        if frame_p.exists():
            todo.append((k, dict(c)))

    if backfill_patches:
        _commit_clip_patches(doc, backfill_patches, root)

    created = 0
    not_visible = 0
    failed = 0
    failures: list[dict[str, str]] = []
    pending_patches: dict[str, dict[str, Any]] = {}
    spend_lock = threading.Lock()
    stop_event = threading.Event()
    spend = {"usd": 0.0}
    abort_reason: dict[str, str] = {}

    if todo:
        client = _make_genai_client(root=root.parent if root.name == "legacy" else root)
        from google.genai import types

        def _loc_one(item: tuple[str, dict[str, Any]]) -> tuple[str, dict[str, Any]]:
            k, c = item
            if stop_event.is_set():
                return k, {"status": "aborted"}
            with spend_lock:
                if spend["usd"] >= max_usd:
                    abort_reason["msg"] = f"max_usd reached (${spend['usd']:.4f} >= ${max_usd:.2f})"
                    stop_event.set()
                    return k, {"status": "aborted"}
            frame_p = root / str(c.get("frame_rel") or f"crops/{k}_frame.jpg")
            ex_id = c.get("final_ex_id") or c.get("ex_id") or "other"
            ex_name = ex_map.get(ex_id, ex_id)
            try:
                cfg_kwargs: dict[str, Any] = {
                    "system_instruction": SLEEVE_LOC_SYSTEM,
                    "response_mime_type": "application/json",
                    "response_schema": SLEEVE_LOC_SCHEMA,
                    "temperature": 0.0,
                    "max_output_tokens": 2048,
                }
                mr = _resolve_media_res_enum(types, "medium")
                if mr is not None:
                    cfg_kwargs["media_resolution"] = mr
                if hasattr(types, "ThinkingConfig") and hasattr(types, "ThinkingLevel"):
                    cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)
                resp = client.models.generate_content(
                    model=STAGE2_MODEL,
                    contents=[
                        types.Part.from_bytes(data=frame_p.read_bytes(), mime_type="image/jpeg"),
                        f"Exercise: {ex_name}. Locate the closest, clearest loaded barbell sleeve with ALL plates.",
                    ],
                    config=types.GenerateContentConfig(**cfg_kwargs),
                )
            except Exception as exc:
                if is_spend_cap_error(exc):
                    abort_reason["msg"] = str(exc)[:180]
                    stop_event.set()
                return k, {"status": "error", "error": str(exc)[:180]}

            usage = _extract_usage(resp)
            rec = record_legacy_usage(root, stage="sleeve_crop", model=STAGE2_MODEL, clip_id=k, usage=usage)
            with spend_lock:
                spend["usd"] += float(rec["est_usd"])
            try:
                parsed = json.loads(resp.text or "{}")
            except Exception:
                return k, {"status": "error", "error": "invalid_json"}
            if not parsed.get("sleeve_visible"):
                return k, {"status": "not_visible", "view": str(parsed.get("view") or "occluded")}
            out_p = root / "crops" / f"{k}_sleeve.jpg"
            cinfo = crop_sleeve_from_box2d(frame_p, parsed.get("box_2d") or [], out_p, pad_frac=0.22)
            if not cinfo.get("ok"):
                return k, {"status": "error", "error": str(cinfo.get("error") or "crop_failed")}
            if c.get("is_plate_ref") and not c.get("manual_crop_rel"):
                ref_dir = root / "plate_refs"
                ref_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(out_p, ref_dir / f"{k}_ref.jpg")
            return k, {
                "status": "ok",
                "sleeve_crop_rel": f"crops/{k}_sleeve.jpg",
                "sleeve_view": str(parsed.get("view") or "angled"),
                "width": cinfo["width"],
                "height": cinfo["height"],
            }

        done = 0
        t0 = time.time()
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            futs = [ex.submit(_loc_one, it) for it in todo]
            try:
                for fut in concurrent.futures.as_completed(futs):
                    done += 1
                    k, res = fut.result()
                    st = res.get("status")
                    if st == "ok":
                        created += 1
                        pending_patches[k] = {
                            "sleeve_crop_rel": res["sleeve_crop_rel"],
                            "sleeve_view": res["sleeve_view"],
                        }
                    elif st == "not_visible":
                        not_visible += 1
                    elif st == "error":
                        failed += 1
                        failures.append({"clip_id": k, "error": str(res.get("error") or "unknown")})
                    if len(pending_patches) >= 15:
                        _commit_clip_patches(doc, pending_patches, root)
                        pending_patches.clear()
                    if progress_cb and (done == 1 or done % 15 == 0 or done == len(todo)):
                        elapsed = time.time() - t0
                        eta = (elapsed / done) * (len(todo) - done) if done else 0.0
                        progress_cb(
                            f"[SleeveCrops {done}/{len(todo)}] created={created} not_vis={not_visible} "
                            f"fail={failed} spend=${spend['usd']:.4f} | ETA {eta:.0f}s"
                        )
                    if stop_event.is_set():
                        break
            finally:
                aborted = stop_event.is_set()
                stop_event.set()
                ex.shutdown(wait=not aborted, cancel_futures=aborted)
        if pending_patches:
            _commit_clip_patches(doc, pending_patches, root)

    return {
        "todo": len(todo),
        "backfilled": len(backfill_patches),
        "created": created,
        "not_visible": not_visible,
        "failed": failed,
        "est_usd": round(spend["usd"], 4),
        "aborted": abort_reason.get("msg"),
        "failures": failures[:10],
    }


def refresh_plate_ref_images(root: Path = DEFAULT_LEGACY_ROOT) -> dict[str, Any]:
    """Upgrade saved plate_refs/*_ref.jpg from old multi-panel collages to tight manual/sleeve crops."""
    doc = ltp.load_manifest(root)
    refs = load_plate_refs(root)
    ref_dir = root / "plate_refs"
    ref_dir.mkdir(parents=True, exist_ok=True)
    updated = 0
    skipped = 0
    for ref in refs:
        cid = str(ref.get("clip_id") or "")
        clip = doc.get("clips", {}).get(cid) or {}
        src_p: Path | None = None
        for rel_key in ("manual_crop_rel", "sleeve_crop_rel"):
            rel = str(clip.get(rel_key) or "").strip()
            if rel and (root / rel).exists():
                src_p = root / rel
                break
        if src_p is None:
            skipped += 1
            continue
        dst_p = ref_dir / f"{cid}_ref.jpg"
        shutil.copy2(src_p, dst_p)
        ref["image_path"] = str(dst_p)
        ref["image_rel"] = f"plate_refs/{dst_p.name}"
        updated += 1
    if updated:
        save_plate_refs(refs, root)
    return {"total_refs": len(refs), "updated": updated, "skipped": skipped}


def prep_plate_sheets(
    root: Path = DEFAULT_LEGACY_ROOT,
    workers: int = 4,
    progress_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Generate free local 6-panel plate zoom sheets for classified lifts (0 API calls)."""
    ltp.ensure_legacy_dirs(root)
    doc = ltp.load_manifest(root)
    todo: list[tuple[str, dict[str, Any]]] = []
    for k, c in doc["clips"].items():
        if c.get("is_lift") is not True:
            continue
        sheet_p = root / "crops" / f"{k}_plates.jpg"
        if not sheet_p.exists():
            src = Path(str(c.get("raw_path") or ""))
            if src.exists():
                todo.append((k, dict(c)))

    created = 0
    failed = 0
    pending_patches: dict[str, dict[str, Any]] = {}

    def _do(item: tuple[str, dict[str, Any]]) -> tuple[str, bool]:
        k, c = item
        src = Path(str(c["raw_path"]))
        dur = float(c.get("duration_sec") or 0.0)
        s = float(c["start_sec"]) if c.get("start_sec") is not None else 0.0
        e = float(c["end_sec"]) if c.get("end_sec") is not None else dur
        eq = str(c.get("equip") or "bb")
        sheet_p = root / "crops" / f"{k}_plates.jpg"
        info = build_plate_inspection_sheet(src, sheet_p, start_sec=s, end_sec=e, equip=eq)
        return k, bool(info.get("ok"))

    if todo:
        done = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            for k, ok in ex.map(_do, todo):
                done += 1
                if ok:
                    created += 1
                    pending_patches[k] = {"plate_crop_rel": f"crops/{k}_plates.jpg"}
                else:
                    failed += 1
                if len(pending_patches) >= 20:
                    _commit_clip_patches(doc, pending_patches, root)
                    pending_patches.clear()
                if progress_cb and (done == 1 or done % 20 == 0 or done == len(todo)):
                    progress_cb(f"[Sheets {done}/{len(todo)}] created={created} failed={failed}")
        if pending_patches:
            _commit_clip_patches(doc, pending_patches, root)

    return {"todo": len(todo), "created": created, "failed": failed}


_ARMORY_DVR_RE = re.compile(r"^(?:\d{2}_)?[A-Z][a-z]+(?:_[A-Za-z]+)+_\d{6}_[0-9a-f]{6}")
_TILDE_DUP_RE = re.compile(r"~\d+(?=\.[^.]+$)")
_LIVE_PHOTO_MP4_RE = re.compile(r"^IMG_\d+\.MP4$")
_NON_OWNER_FILENAMES = frozenset({"VID-20241124-WA0000.mp4"})


def clean_legacy_queue(
    root: Path = DEFAULT_LEGACY_ROOT,
    log_path: Path | None = None,
) -> dict[str, Any]:
    """Non-destructively filter redundant/non-Dave clips from pending Stage 2 queue.

    All filtered clips stay recoverable via ``↩ Restore as Lift`` in ``/legacy-audit``.
    """
    eff_log = log_path if log_path is not None else (root / "takeout_ai_run.log")
    log_s2_nonlifts: set[str] = set()
    if eff_log.exists():
        pat = re.compile(r"^\[Stage2\s+[^\]]+\]\s+(.+?)\s+->\s+NOT_A_LIFT\b")
        for line in eff_log.read_text(encoding="utf-8", errors="replace").splitlines():
            m = pat.match(line)
            if m:
                log_s2_nonlifts.add(m.group(1))

    stats: dict[str, int] = {
        "log_non_lifts_restored": 0,
        "tilde_dups_skipped": 0,
        "dates_backfilled": 0,
        "armory_dvr_skipped": 0,
        "screen_recordings_skipped": 0,
        "non_owner_skipped": 0,
        "live_photos_skipped": 0,
        "pending_before": 0,
        "pending_after": 0,
    }

    def _mutate(doc: dict[str, Any]) -> None:
        clips = doc.setdefault("clips", {})
        pending_keys = [
            k for k, c in clips.items()
            if c.get("stage2_status") != "done"
            and c.get("stage1b_candidate", True)
            and c.get("review_status") == "pending"
        ]
        stats["pending_before"] = len(pending_keys)

        # Index raw (non-tilde) siblings by lowercased stem across all clips
        raw_by_stem: dict[str, str] = {}
        for k, c in clips.items():
            nm = str(c.get("original_name") or "")
            if not _TILDE_DUP_RE.search(nm):
                raw_by_stem.setdefault(Path(nm).stem.lower(), k)

        for k in pending_keys:
            c = clips[k]
            nm = str(c.get("original_name") or "")
            dur = float(c.get("duration_sec") or 0.0)

            # 1. Google Photos ~N edited duplicates (borrow better date onto raw sibling first)
            if _TILDE_DUP_RE.search(nm):
                base_stem = _TILDE_DUP_RE.sub("", Path(nm).name)
                base_stem_no_ext = Path(base_stem).stem.lower()
                raw_cid = raw_by_stem.get(base_stem_no_ext)
                if raw_cid and raw_cid != k:
                    raw_c = clips[raw_cid]
                    raw_date = str(raw_c.get("date") or "")
                    sib_date = str(c.get("date") or "")
                    if (
                        (raw_c.get("timestamp_source") == "folder_year" or raw_date.endswith("-01-01"))
                        and sib_date
                        and not sib_date.endswith("-01-01")
                        and c.get("timestamp_source") != "folder_year"
                    ):
                        raw_c["date"] = sib_date
                        raw_c["captured_ms"] = c.get("captured_ms")
                        raw_c["timestamp_source"] = "edit_sibling"
                        stats["dates_backfilled"] += 1
                    c.update({
                        "stage2_status": "done",
                        "is_lift": False,
                        "verdict": "NOT_A_LIFT",
                        "triage_status": "duplicate",
                        "duplicate_of": raw_cid,
                        "ex_id": "other",
                        "ex_name_guess": "Duplicate (~N)",
                        "set_count": 0,
                        "sets": [],
                        "reason": f"Google Photos edited duplicate of {raw_c.get('original_name')}",
                    })
                    stats["tilde_dups_skipped"] += 1
                    continue

            # 2. ArmoryCam DVR exports already in Armory Fit
            if _ARMORY_DVR_RE.match(nm):
                c.update({
                    "stage2_status": "done",
                    "is_lift": False,
                    "verdict": "NOT_A_LIFT",
                    "triage_status": "armory_dvr_dupe",
                    "ex_id": "other",
                    "ex_name_guess": "ArmoryCam Export",
                    "set_count": 0,
                    "sets": [],
                    "reason": "Already recorded by ArmoryCam DVR",
                })
                stats["armory_dvr_skipped"] += 1
                continue

            # 3. Screen recordings
            if nm.lower().startswith("screen-"):
                c.update({
                    "stage2_status": "done",
                    "is_lift": False,
                    "verdict": "NOT_A_LIFT",
                    "triage_status": "screen_recording",
                    "ex_id": "other",
                    "ex_name_guess": "Screen Recording",
                    "set_count": 0,
                    "sets": [],
                    "reason": "Screen recording (not Dave lifting)",
                })
                stats["screen_recordings_skipped"] += 1
                continue

            # 4. Verified non-owner coaching video
            if nm in _NON_OWNER_FILENAMES:
                c.update({
                    "stage2_status": "done",
                    "is_owner": False,
                    "is_lift": False,
                    "verdict": "NOT_A_LIFT",
                    "triage_status": "non_owner_coaching",
                    "ex_id": "other",
                    "ex_name_guess": "Non-Owner Video",
                    "set_count": 0,
                    "sets": [],
                    "reason": "Verified non-owner coaching/reference video",
                })
                stats["non_owner_skipped"] += 1
                continue

            # 5. iOS Live Photo micro-clips (<3.0s)
            if _LIVE_PHOTO_MP4_RE.match(nm) and 0.0 < dur < 3.0:
                c.update({
                    "stage2_status": "done",
                    "is_lift": False,
                    "verdict": "NOT_A_LIFT",
                    "triage_status": "live_photo_micro",
                    "ex_id": "other",
                    "ex_name_guess": "Live Photo (<3s)",
                    "set_count": 0,
                    "sets": [],
                    "reason": f"iOS Live Photo micro-clip ({dur:.2f}s)",
                })
                stats["live_photos_skipped"] += 1
                continue

            # 6. Restore Stage 2 NOT_A_LIFT already paid for in overnight log
            if nm in log_s2_nonlifts:
                c.update({
                    "stage2_status": "done",
                    "is_lift": False,
                    "verdict": "NOT_A_LIFT",
                    "triage_status": "non_lift",
                    "ex_id": "other",
                    "ex_name_guess": "Non-Lift",
                    "set_count": 0,
                    "sets": [],
                    "reason": "[log] Restored Stage 2 NOT_A_LIFT from overnight log",
                })
                stats["log_non_lifts_restored"] += 1
                continue

        stats["pending_after"] = sum(
            1 for c in clips.values()
            if c.get("stage2_status") != "done"
            and c.get("stage1b_candidate", True)
            and c.get("review_status") == "pending"
        )

    ltp.update_manifest_atomic(_mutate, root)
    return stats


def _build_same_day_context(doc: dict[str, Any], target_clip: dict[str, Any]) -> str:
    """Build compact progression hint from earlier sets on the same workout date."""
    t_date = str(target_clip.get("date") or "")
    t_ms = int(target_clip.get("captured_ms") or 0)
    t_id = str(target_clip.get("clip_id") or "")
    if not t_date:
        return ""
    rows: list[tuple[int, str]] = []
    for cid, c in doc.get("clips", {}).items():
        if cid == t_id or c.get("is_lift") is not True or str(c.get("date") or "") != t_date:
            continue
        c_ms = int(c.get("captured_ms") or 0)
        if t_ms and c_ms > t_ms:
            continue
        wt = c.get("final_weight_lb") if c.get("final_weight_lb") is not None else c.get("estimated_total_lb")
        if wt is None:
            continue
        ex_lbl = c.get("final_ex_id") or c.get("ex_id") or "lift"
        reps = c.get("final_reps") if c.get("final_reps") is not None else c.get("estimated_reps")
        rows.append((c_ms, f"- {ex_lbl}: {float(wt):g} lb × {reps if reps is not None else '?'}"))
    if not rows:
        return ""
    rows.sort(key=lambda x: x[0])
    return "\n".join(line for _, line in rows[-6:])


def _schema_to_rest_json(schema: Any) -> Any:
    """Convert Python JSON schema dict into Gemini Batch REST schema format."""
    if isinstance(schema, dict):
        out: dict[str, Any] = {}
        for k, v in schema.items():
            if k == "type" and isinstance(v, str):
                out[k] = v.upper()
            else:
                out[k] = _schema_to_rest_json(v)
        return out
    if isinstance(schema, list):
        return [_schema_to_rest_json(x) for x in schema]
    return schema


def _build_stage2_batch_request(
    clip: dict[str, Any],
    *,
    mp4_bytes: bytes,
    used_fps: float,
    used_h: int,
    dur: float,
    exercises: list[dict[str, Any]],
    media_res: str = "low",
    thinking: str = "medium",
    owner_ref_bytes: bytes | None = None,
) -> dict[str, Any]:
    parts: list[dict[str, Any]] = []
    if owner_ref_bytes:
        parts.append({"text": "REFERENCE OWNER (Dave — verify `is_owner=true` ONLY if the lifter matches Dave or is in his home gym):"})
        parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(owner_ref_bytes).decode("ascii")}})
    parts.append({
        "inlineData": {"mimeType": "video/mp4", "data": base64.b64encode(mp4_bytes).decode("ascii")},
        "videoMetadata": {"fps": used_fps},
    })
    parts.append({
        "text": (
            f"Filename: {clip.get('original_name')}\n"
            f"Date: {clip.get('date')}\n"
            f"Video duration: {dur:.2f}s (sampled at {used_fps:g} fps, short-edge {used_h}p)\n"
            "Watch the entire clip from 0.0s to the end and classify it."
        )
    })
    sys_inst = STAGE2_SYSTEM_BASE + _compact_library_prompt_block(exercises)
    mr_map = {"low": "MEDIA_RESOLUTION_LOW", "medium": "MEDIA_RESOLUTION_MEDIUM", "high": "MEDIA_RESOLUTION_HIGH"}
    th_map = {"low": "LOW", "medium": "MEDIUM", "high": "HIGH"}
    return {
        "key": str(clip["clip_id"]),
        "request": {
            "systemInstruction": {"parts": [{"text": sys_inst}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "temperature": 0.0,
                "responseMimeType": "application/json",
                "responseSchema": _schema_to_rest_json(STAGE2_SCHEMA),
                "mediaResolution": mr_map.get(str(media_res).lower(), "MEDIA_RESOLUTION_LOW"),
                "thinkingConfig": {"thinkingLevel": th_map.get(str(thinking).lower(), "MEDIUM")},
            },
        },
    }


def _extract_batch_response_text_and_usage(row: dict[str, Any]) -> tuple[str | None, dict[str, int], str | None]:
    resp = row.get("response") or {}
    err = row.get("error")
    if err and not resp:
        return None, {"prompt": 0, "output": 0, "thoughts": 0, "total": 0}, None
    cands = resp.get("candidates") or []
    text = None
    if cands:
        parts = ((cands[0].get("content") or {}).get("parts") or [])
        texts = [str(p.get("text") or "") for p in parts if isinstance(p, dict) and p.get("text") and not p.get("thought")]
        if texts:
            text = "".join(texts).strip()
    um = resp.get("usageMetadata") or {}
    prompt = int(um.get("promptTokenCount") or 0)
    output = int(um.get("candidatesTokenCount") or 0)
    thoughts = int(um.get("thoughtsTokenCount") or 0)
    total = int(um.get("totalTokenCount") or (prompt + output + thoughts))
    return text, {"prompt": prompt, "output": output, "thoughts": thoughts, "total": total}, resp.get("modelVersion")


def _batch_jobs_path(root: Path) -> Path:
    return root / "batch_jobs.json"


def _load_batch_jobs(root: Path) -> list[dict[str, Any]]:
    p = _batch_jobs_path(root)
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, list):
                return d
        except Exception:
            pass
    return []


def _save_batch_jobs(jobs: list[dict[str, Any]], root: Path) -> None:
    p = _batch_jobs_path(root)
    tmp = p.with_name(f".batch_jobs.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(jobs, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def submit_stage2_batch(
    *,
    root: Path = DEFAULT_LEGACY_ROOT,
    limit: int | None = None,
    force: bool = False,
    media_res: str = "low",
    thinking: str = "medium",
    video_quality: str = "short480_4fps",
    owner_ref_path: Path | None = OWNER_REF_SHEET_PATH,
    progress_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    doc = ltp.load_manifest(root)
    exercises = load_armory_library()
    targets = sorted(doc["clips"].keys(), key=lambda k: doc["clips"][k].get("captured_ms") or 0)
    todo_s2 = [
        k for k in targets
        if (force or doc["clips"][k].get("stage2_status") != "done")
        and doc["clips"][k].get("stage1b_candidate", True)
    ]
    if limit is not None and limit > 0:
        todo_s2 = todo_s2[:limit]
    if not todo_s2:
        return {"status": "empty", "submitted_jobs": 0, "clips": 0}

    owner_bytes = owner_ref_path.read_bytes() if (owner_ref_path and owner_ref_path.exists()) else None
    batch_dir = root / "batch_tmp"
    batch_dir.mkdir(parents=True, exist_ok=True)
    client = _make_genai_client(root=root.parent if root.parent.exists() else Path(r"S:\ArmoryCam"))

    jobs_meta = _load_batch_jobs(root)
    chunk_idx = 0
    chunk_bytes = 0
    chunk_lines: list[str] = []
    chunk_clip_meta: dict[str, dict[str, Any]] = {}
    submitted: list[dict[str, Any]] = []

    def _flush_chunk() -> None:
        nonlocal chunk_idx, chunk_bytes, chunk_lines, chunk_clip_meta
        if not chunk_lines:
            return
        chunk_idx += 1
        jpath = batch_dir / f"stage2_chunk_{int(time.time())}_{chunk_idx}.jsonl"
        jpath.write_text("\n".join(chunk_lines) + "\n", encoding="utf-8")
        if progress_cb:
            progress_cb(f"[Batch S2] Uploading chunk {chunk_idx} ({len(chunk_lines)} clips, {jpath.stat().st_size / 1e6:.1f} MB)...")
        uploaded = client.files.upload(file=str(jpath), config={"mime_type": "application/jsonl"})
        job = client.batches.create(
            model=STAGE2_MODEL,
            src=str(uploaded.name),
            config={"display_name": f"armory-legacy-s2-chunk{chunk_idx}"},
        )
        rec = {
            "job_name": str(job.name),
            "stage": "stage2",
            "model": STAGE2_MODEL,
            "state": str(getattr(job, "state", "JOB_STATE_PENDING")),
            "uploaded_file": str(uploaded.name),
            "clip_count": len(chunk_lines),
            "clip_meta": chunk_clip_meta,
            "applied": False,
            "submitted_at": ltp._utc_now_iso(),
        }
        jobs_meta.append(rec)
        submitted.append({"job_name": rec["job_name"], "clips": rec["clip_count"]})
        _save_batch_jobs(jobs_meta, root)
        jpath.unlink(missing_ok=True)
        chunk_lines = []
        chunk_bytes = 0
        chunk_clip_meta = {}

    for i, k in enumerate(todo_s2, 1):
        c = doc["clips"][k]
        src = Path(str(c.get("raw_path") or ""))
        if not src.exists():
            continue
        dur = float(c.get("duration_sec") or gvr.probe_duration(src))
        if dur < 1.2:
            continue
        with tempfile.TemporaryDirectory(prefix="armory_b_s2_") as td:
            dst = Path(td) / f"{src.stem}_b.mp4"
            try:
                mp4_bytes, used_fps, used_h = gvr.compress_video_for_referee(src, dst, dur, quality=video_quality)
            except (subprocess.TimeoutExpired, subprocess.CalledProcessError, OSError) as exc:
                _commit_clip_patches(doc, {k: {"stage2_status": "error", "stage2_error": f"ffmpeg_transcode_failed: {type(exc).__name__}"}}, root)
                continue
        req = _build_stage2_batch_request(
            c,
            mp4_bytes=mp4_bytes,
            used_fps=used_fps,
            used_h=used_h,
            dur=dur,
            exercises=exercises,
            media_res=media_res,
            thinking=thinking,
            owner_ref_bytes=owner_bytes,
        )
        line = json.dumps(req)
        lbytes = len(line.encode("utf-8"))
        if chunk_lines and (chunk_bytes + lbytes) > _BATCH_CHUNK_MAX_BYTES:
            _flush_chunk()
        chunk_lines.append(line)
        chunk_bytes += lbytes
        chunk_clip_meta[k] = {"dur": dur, "used_fps": used_fps, "video_kb": round(len(mp4_bytes) / 1024.0, 1)}
        if progress_cb and (i == 1 or i % 15 == 0 or i == len(todo_s2)):
            progress_cb(f"[Batch Prep S2 {i}/{len(todo_s2)}] chunk_mb={chunk_bytes / 1e6:.1f}")

    _flush_chunk()
    shutil.rmtree(batch_dir, ignore_errors=True)
    return {"status": "submitted", "submitted_jobs": len(submitted), "jobs": submitted, "clips": len(todo_s2)}


def _build_stage3_batch_request(
    clip: dict[str, Any],
    *,
    sheet_bytes: bytes,
    refs: list[dict[str, Any]],
    same_day_context: str = "",
    thinking: str = "high",
    context_bytes: bytes | None = None,
    image_mode: str = "sheet",
) -> dict[str, Any]:
    parts: list[dict[str, Any]] = []
    if refs:
        parts.append({"text": "Labeled reference images from Dave's own home gym (match these exact plate sizes/colors):"})
        for idx, ref in enumerate(refs, 1):
            rp = Path(str(ref["image_path"]))
            parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(rp.read_bytes()).decode("ascii")}})
            lbl = f"REF {idx}: {ref.get('ex_name', ref.get('equip', ''))} — {ref.get('weight_lb')} lb"
            if ref.get("plates_per_side_lb"):
                lbl += f" (per side: {ref['plates_per_side_lb']})"
            parts.append({"text": lbl})
    if image_mode == "sleeve_plus_frame":
        if context_bytes:
            parts.append({"text": "TARGET FULL-FRAME CONTEXT (use to identify the active bar, venue, and ignore wall-mounted storage plates):"})
            parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(context_bytes).decode("ascii")}})
        parts.append({"text": "TARGET CLOSE-UP SLEEVE CROP (count ONLY plates slid onto this active chrome barbell sleeve; ignore wall/rack plates):"})
        parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(sheet_bytes).decode("ascii")}})
    else:
        parts.append({"text": "TARGET CLIP TO READ:"})
        parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(sheet_bytes).decode("ascii")}})
    prompt_txt = (
        f"Exercise: {clip.get('ex_name_guess') or clip.get('ex_id') or 'Lift'} (equip={clip.get('equip') or 'other'})\n"
        f"Date: {clip.get('date')}\n"
        f"Prior venue guess: {clip.get('venue') or 'unknown'}\n"
    )
    if same_day_context:
        prompt_txt += f"Earlier sets from this same workout date (for progression context):\n{same_day_context}\n"
    prompt_txt += "Count plates carefully on BOTH sides (or read DB/stack/BW load) and return exact JSON."
    parts.append({"text": prompt_txt})
    th_map = {"low": "LOW", "medium": "MEDIUM", "high": "HIGH"}
    return {
        "key": str(clip["clip_id"]),
        "request": {
            "systemInstruction": {"parts": [{"text": STAGE3_SYSTEM}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "temperature": 0.0,
                "responseMimeType": "application/json",
                "responseSchema": _schema_to_rest_json(STAGE3_SCHEMA),
                "mediaResolution": "MEDIA_RESOLUTION_HIGH",
                "thinkingConfig": {"thinkingLevel": th_map.get(str(thinking).lower(), "HIGH")},
            },
        },
    }


def submit_stage3_batch(
    *,
    root: Path = DEFAULT_LEGACY_ROOT,
    limit: int | None = None,
    force: bool = False,
    thinking: str = "high",
    all_equip: bool = False,
    progress_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    doc = ltp.load_manifest(root)
    targets = sorted(doc["clips"].keys(), key=lambda k: doc["clips"][k].get("captured_ms") or 0)
    todo_s3 = [
        k for k in targets
        if doc["clips"][k].get("is_lift") is True
        and (force or doc["clips"][k].get("stage3_status") != "done")
    ]
    if limit is not None and limit > 0:
        todo_s3 = todo_s3[:limit]

    # Resolve free bw/non-plate clips immediately before batching
    plate_todo: list[str] = []
    free_patches: dict[str, dict[str, Any]] = {}
    for k in todo_s3:
        eq = str(doc["clips"][k].get("equip") or "other").lower().strip()
        if not all_equip and eq == "bw":
            free_patches[k] = {
                "stage3_status": "done",
                "estimated_total_lb": 0.0,
                "bar_tare_lb": 0.0,
                "plates_per_side_lb": [],
                "per_hand_lb": None,
                "plate_visibility": "not_applicable",
                "plate_confidence": 0.99,
                "plate_math_str": "0 lb (BW)",
                "solver_valid": True,
                "needs_verify": False,
                "plate_reason": "Bodyweight exercise (0 lb added load)",
            }
        elif not all_equip and eq not in ("bb", "smith", "db"):
            free_patches[k] = {
                "stage3_status": "skipped_non_plate",
                "plate_visibility": "not_applicable",
                "needs_verify": True,
                "plate_reason": f"Skipped plate AI for {eq} (enter stack weight in UI)",
            }
        else:
            plate_todo.append(k)
    if free_patches:
        _commit_clip_patches(doc, free_patches, root)
    if not plate_todo:
        return {"status": "empty", "submitted_jobs": 0, "free_resolved": len(free_patches)}

    all_refs = load_plate_refs(root)
    batch_dir = root / "batch_tmp"
    batch_dir.mkdir(parents=True, exist_ok=True)
    client = _make_genai_client(root=root.parent if root.parent.exists() else Path(r"S:\ArmoryCam"))
    jobs_meta = _load_batch_jobs(root)
    lines: list[str] = []
    clip_meta: dict[str, dict[str, Any]] = {}

    for k in plate_todo:
        c = doc["clips"][k]
        img_info = _resolve_stage3_images(c, root, force_sheet=force)
        if not img_info.get("ok"):
            continue
        eq = str(c.get("equip") or "other")
        refs = pick_few_shot_refs(all_refs, equip=eq, limit=4, exclude_clip_id=k)
        ctx = _build_same_day_context(doc, c)
        ctx_p = img_info.get("context_path")
        ctx_bytes = Path(ctx_p).read_bytes() if (ctx_p is not None and Path(ctx_p).exists()) else None
        req = _build_stage3_batch_request(
            c,
            sheet_bytes=Path(img_info["primary_path"]).read_bytes(),
            refs=refs,
            same_day_context=ctx,
            thinking=thinking,
            context_bytes=ctx_bytes,
            image_mode=str(img_info["mode"]),
        )
        lines.append(json.dumps(req))
        clip_meta[k] = {
            "equip": eq,
            "venue": str(c.get("venue") or "unknown"),
            "sheet_rel": str(img_info["primary_rel"]),
            "image_mode": str(img_info["mode"]),
            "refs_used": len(refs),
        }

    if not lines:
        return {"status": "empty", "submitted_jobs": 0, "free_resolved": len(free_patches)}

    jpath = batch_dir / f"stage3_{int(time.time())}.jsonl"
    jpath.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if progress_cb:
        progress_cb(f"[Batch S3] Uploading {len(lines)} sheets ({jpath.stat().st_size / 1e6:.1f} MB)...")
    uploaded = client.files.upload(file=str(jpath), config={"mime_type": "application/jsonl"})
    job = client.batches.create(
        model=STAGE3_MODEL,
        src=str(uploaded.name),
        config={"display_name": f"armory-legacy-s3-{len(lines)}"},
    )
    rec = {
        "job_name": str(job.name),
        "stage": "stage3",
        "model": STAGE3_MODEL,
        "state": str(getattr(job, "state", "JOB_STATE_PENDING")),
        "uploaded_file": str(uploaded.name),
        "clip_count": len(lines),
        "clip_meta": clip_meta,
        "applied": False,
        "submitted_at": ltp._utc_now_iso(),
    }
    jobs_meta.append(rec)
    _save_batch_jobs(jobs_meta, root)
    jpath.unlink(missing_ok=True)
    shutil.rmtree(batch_dir, ignore_errors=True)
    return {"status": "submitted", "submitted_jobs": 1, "job_name": rec["job_name"], "clips": len(lines), "free_resolved": len(free_patches)}


def poll_batch_jobs(
    *,
    root: Path = DEFAULT_LEGACY_ROOT,
    wait: bool = False,
    poll_sec: int = 30,
    progress_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Check pending Gemini Batch jobs and apply completed JSONL outputs into ``manifest.json``."""
    jobs = _load_batch_jobs(root)
    if not jobs:
        return {"status": "no_jobs", "applied_clips": 0}
    client = _make_genai_client(root=root.parent if root.parent.exists() else Path(r"S:\ArmoryCam"))
    exercises = load_armory_library()
    ex_id_set = {e["id"] for e in exercises}
    doc = ltp.load_manifest(root)
    applied_clips = 0
    total_usd = 0.0

    while True:
        still_active = 0
        for rec in jobs:
            if rec.get("applied"):
                continue
            job = client.batches.get(name=rec["job_name"])
            state = str(getattr(job, "state", ""))
            rec["state"] = state
            if "SUCCEEDED" in state:
                dest_name = getattr(getattr(job, "dest", None), "file_name", None)
                if not dest_name:
                    rec["applied"] = True
                    rec["error"] = "no_dest_file"
                    continue
                raw_bytes = client.files.download(file=dest_name)
                lines = raw_bytes.decode("utf-8", errors="replace").splitlines()
                patches: dict[str, dict[str, Any]] = {}
                for ln in lines:
                    if not ln.strip():
                        continue
                    row = json.loads(ln)
                    cid = str(row.get("key") or "")
                    if not cid:
                        continue
                    text, usage, mver = _extract_batch_response_text_and_usage(row)
                    meta = (rec.get("clip_meta") or {}).get(cid) or {}
                    if not text:
                        st_key = "stage2_status" if rec["stage"] == "stage2" else "stage3_status"
                        err_key = "stage2_error" if rec["stage"] == "stage2" else "stage3_error"
                        patches[cid] = {st_key: "error", err_key: str(row.get("error") or "empty_response")[:200]}
                        continue
                    try:
                        data = json.loads(text)
                    except Exception as exc:
                        st_key = "stage2_status" if rec["stage"] == "stage2" else "stage3_status"
                        err_key = "stage2_error" if rec["stage"] == "stage2" else "stage3_error"
                        patches[cid] = {st_key: "error", err_key: f"bad_json: {exc}"[:200]}
                        continue
                    if rec["stage"] == "stage2":
                        c_dur = float(meta.get("dur") or doc["clips"].get(cid, {}).get("duration_sec") or 0.0)
                        patch = _parse_stage2_response_dict(
                            data,
                            dur=c_dur,
                            ex_id_set=ex_id_set,
                            usage=usage,
                            model_version=mver,
                            thumb_rel=f"crops/{cid}_thumb.jpg" if (root / "crops" / f"{cid}_thumb.jpg").exists() else None,
                            video_kb=float(meta.get("video_kb") or 0.0),
                            used_fps=float(meta.get("used_fps") or 4.0),
                        )
                        raw_p_str = doc["clips"].get(cid, {}).get("raw_path")
                        if raw_p_str and patch.get("is_lift") and patch.get("start_sec") is not None and patch.get("end_sec") is not None:
                            try:
                                try:
                                    from . import legacy_rep_verifier as _lrv
                                except ImportError:
                                    import legacy_rep_verifier as _lrv  # type: ignore
                                ref = _lrv.refine_legacy_deadlift_trim_bounds(
                                    Path(str(raw_p_str)),
                                    ex_id=str(patch.get("ex_id") or ""),
                                    start_sec=float(patch["start_sec"]),
                                    end_sec=float(patch["end_sec"]),
                                    duration_sec=c_dur,
                                )
                                if ref.get("method") not in ("not_deadlift", "no_raw"):
                                    patch["stage2_raw_start_sec"] = round(float(patch["start_sec"]), 2)
                                    patch["gpu_trim_refined"] = True
                                    patch["gpu_trim_method"] = ref.get("method")
                                    if ref.get("refined"):
                                        patch["start_sec"] = ref["start_sec"]
                                        patch["end_sec"] = ref["end_sec"]
                                    if "break_sec" in ref:
                                        patch["gpu_trim_break_sec"] = ref["break_sec"]
                            except Exception:
                                pass
                    else:
                        patch = _parse_stage3_response_dict(
                            data,
                            equip=str(meta.get("equip") or "bb"),
                            venue=str(meta.get("venue") or "unknown"),
                            sheet_rel=str(meta.get("sheet_rel") or f"crops/{cid}_plates.jpg"),
                            refs_used=int(meta.get("refs_used") or 0),
                            usage=usage,
                            model_version=mver,
                        )
                        if meta.get("image_mode"):
                            patch["stage3_image_mode"] = str(meta["image_mode"])
                    patches[cid] = patch
                    u_row = record_legacy_usage(root, stage=rec["stage"], model=rec["model"], clip_id=cid, usage=usage, batch=True)
                    total_usd += float(u_row.get("est_usd") or 0.0)
                if patches:
                    _commit_clip_patches(doc, patches, root)
                    applied_clips += len(patches)
                rec["applied"] = True
                rec["applied_count"] = len(patches)
                if progress_cb:
                    progress_cb(f"[Batch] Applied {len(patches)} clips from {rec['job_name']} (est ${total_usd:.2f})")
            elif any(x in state for x in ("FAILED", "CANCELLED", "EXPIRED")):
                rec["applied"] = True
                rec["error"] = str(getattr(job, "error", state))[:240]
                if progress_cb:
                    progress_cb(f"[Batch] Terminal state {state} on {rec['job_name']}: {rec['error']}")
            else:
                still_active += 1
                if progress_cb:
                    progress_cb(f"[Batch] {rec['job_name']} ({rec['stage']}, {rec['clip_count']} clips): {state}")
        _save_batch_jobs(jobs, root)
        if not wait or still_active == 0:
            break
        time.sleep(max(10, int(poll_sec)))

    return {"status": "ok" if still_active == 0 else "running", "active_jobs": still_active, "applied_clips": applied_clips, "est_usd": round(total_usd, 4)}


def run_batch(
    *,
    root: Path = DEFAULT_LEGACY_ROOT,
    do_stage1b: bool = True,
    do_stage2: bool = True,
    do_stage3: bool = True,
    do_trim: bool = False,
    clip_id: str | None = None,
    limit: int | None = None,
    force: bool = False,
    workers: int = 3,
    media_res: str = "low",
    thinking: str = "medium",
    stage3_thinking: str = "high",
    video_quality: str = "short480_4fps",
    max_usd: float = 35.0,
    all_equip: bool = False,
    progress_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    ltp.ensure_legacy_dirs(root)
    doc = ltp.load_manifest(root)
    exercises = load_armory_library()
    ex_id_set = {e["id"] for e in exercises}
    client = _make_genai_client()

    targets = [clip_id] if clip_id else sorted(doc["clips"].keys(), key=lambda k: doc["clips"][k].get("captured_ms") or 0)
    targets = [k for k in targets if k in doc["clips"]]

    summary: dict[str, Any] = {
        "status": "ok",
        "stage1b_done": 0,
        "stage1b_non_lift": 0,
        "stage2_done": 0,
        "stage2_err": 0,
        "stage3_done": 0,
        "stage3_err": 0,
        "trimmed": 0,
        "lifts_found": 0,
        "non_lifts": 0,
        "est_usd": 0.0,
        "tokens": {"prompt": 0, "thoughts": 0, "output": 0, "total": 0},
    }

    # --- Stage 1b: Recall-first 5-frame contact-strip triage (parallel) ---
    if do_stage1b:
        todo_1b = [
            k for k in targets
            if (force or (doc["clips"][k].get("stage1b_status") != "done" and doc["clips"][k].get("stage2_status") != "done"))
        ]
        if limit is not None and limit > 0:
            todo_1b = todo_1b[:limit]
        if todo_1b:
            t0 = time.time()
            consec_err = 0
            completed = 0
            dirty = 0
            pending_patches: dict[str, dict[str, Any]] = {}
            s1b_workers = max(1, min(6, max(workers, 4)))
            stop_event = threading.Event()
            abort_pool = False
            ex = concurrent.futures.ThreadPoolExecutor(max_workers=s1b_workers)
            try:
                futs = {
                    ex.submit(run_stage1b_for_clip, client, dict(doc["clips"][k]), root, stop_event=stop_event): k
                    for k in todo_1b
                }
                for fut in concurrent.futures.as_completed(futs):
                    k = futs[fut]
                    try:
                        patch = fut.result()
                    except Exception as exc:
                        patch = {"stage1b_status": "error", "stage1b_error": str(exc)[:240]}
                    if patch.get("aborted"):
                        continue
                    if patch.get("spend_cap_hit"):
                        stop_event.set()
                        abort_pool = True
                        if progress_cb:
                            progress_cb(f"[Stage1b] SPEND_CAP_HIT: {patch.get('spend_cap_error')}")
                        with _MANIFEST_EDIT_LOCK:
                            pending_patches[k] = {"stage1b_status": "pending", "stage2_status": "pending"}
                            _commit_clip_patches(doc, pending_patches, root)
                            pending_patches.clear()
                        summary["status"] = "SPEND_CAP_HIT"
                        summary["error"] = patch.get("spend_cap_error")
                        return summary
                    with _MANIFEST_EDIT_LOCK:
                        doc["clips"][k].update(patch)
                        pending_patches[k] = dict(patch)
                        _add_usage(summary["tokens"], patch.get("usage_stage1b"))
                        if patch.get("usage_stage1b"):
                            u_row = record_legacy_usage(root, stage="stage1b", model=STAGE2_MODEL, clip_id=k, usage=patch.get("usage_stage1b"), batch=False)
                            summary["est_usd"] = round(summary["est_usd"] + float(u_row.get("est_usd") or 0.0), 6)
                        dirty += 1
                        if dirty >= 10:
                            _commit_clip_patches(doc, pending_patches, root)
                            pending_patches.clear()
                            dirty = 0
                    completed += 1
                    if patch.get("stage1b_status") == "done":
                        consec_err = 0
                        summary["stage1b_done"] += 1
                        if patch.get("stage1b_candidate") is False:
                            summary["stage1b_non_lift"] += 1
                    else:
                        consec_err += 1
                    if progress_cb and (completed == 1 or completed % 10 == 0 or completed == len(todo_1b) or doc["clips"][k].get("stage1b_candidate")):
                        elapsed = time.time() - t0
                        eta = (elapsed / completed) * (len(todo_1b) - completed) if completed else 0
                        tag = "CANDIDATE" if doc["clips"][k].get("stage1b_candidate") else "NON_LIFT"
                        progress_cb(
                            f"[Stage1b {completed}/{len(todo_1b)} {completed * 100 // len(todo_1b)}%] "
                            f"{doc['clips'][k].get('original_name')} -> {tag} | ETA {eta:.0f}s | ${summary['est_usd']:.2f}"
                        )
                    if max_usd > 0 and summary["est_usd"] >= max_usd:
                        stop_event.set()
                        abort_pool = True
                        summary["status"] = "BUDGET_CAP_HIT"
                        summary["error"] = f"Run exceeded --max-usd {max_usd:.2f}"
                        return summary
                    if consec_err >= 6:
                        stop_event.set()
                        abort_pool = True
                        raise RuntimeError("Aborting Stage 1b: 6 consecutive Gemini errors")
            finally:
                stop_event.set()
                ex.shutdown(wait=not abort_pool, cancel_futures=abort_pool)
                with _MANIFEST_EDIT_LOCK:
                    if pending_patches:
                        _commit_clip_patches(doc, pending_patches, root)
                        pending_patches.clear()

    # --- Stage 2 ---
    if do_stage2:
        todo_s2 = [
            k for k in targets
            if (force or doc["clips"][k].get("stage2_status") != "done")
            and (not do_stage1b or doc["clips"][k].get("stage1b_candidate", True))
        ]
        if limit is not None and limit > 0:
            todo_s2 = todo_s2[:limit]
        if todo_s2:
            t0 = time.time()
            consec_err = 0
            completed = 0
            stop_event = threading.Event()
            abort_pool = False
            ex = concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers))
            try:
                futs = {
                    ex.submit(
                        run_stage2_for_clip,
                        client,
                        dict(doc["clips"][k]),
                        exercises,
                        ex_id_set,
                        root,
                        stop_event=stop_event,
                        media_res=media_res,
                        thinking=thinking,
                        video_quality=video_quality,
                    ): k
                    for k in todo_s2
                }
                for fut in concurrent.futures.as_completed(futs):
                    k = futs[fut]
                    try:
                        patch = fut.result()
                    except Exception as exc:
                        patch = {"stage2_status": "error", "stage2_error": str(exc)[:240]}
                    if patch.get("aborted"):
                        continue
                    if patch.get("spend_cap_hit"):
                        stop_event.set()
                        abort_pool = True
                        if progress_cb:
                            progress_cb(f"[Stage2] SPEND_CAP_HIT: {patch.get('spend_cap_error')}")
                        with _MANIFEST_EDIT_LOCK:
                            _commit_clip_patches(doc, {k: {"stage2_status": "pending"}}, root, pops={k: ["stage2_error"]})
                        summary["status"] = "SPEND_CAP_HIT"
                        summary["error"] = patch.get("spend_cap_error")
                        return summary
                    with _MANIFEST_EDIT_LOCK:
                        _commit_clip_patches(doc, {k: patch}, root)
                    _add_usage(summary["tokens"], patch.get("usage_stage2"))
                    summary["est_usd"] = round(summary["est_usd"] + estimate_legacy_cost_usd(STAGE2_MODEL, patch.get("usage_stage2"), batch=False), 6)
                    completed += 1
                    if patch.get("stage2_status") == "done":
                        consec_err = 0
                        summary["stage2_done"] += 1
                    else:
                        consec_err += 1
                        summary["stage2_err"] += 1
                    elapsed = time.time() - t0
                    eta = (elapsed / completed) * (len(todo_s2) - completed) if completed else 0
                    if progress_cb:
                        c = doc["clips"][k]
                        lbl = f"{c.get('ex_id')} ({c.get('estimated_reps')}r {c.get('verdict')})" if c.get("is_lift") else ("NOT_OWNER" if c.get("is_owner") is False else "NOT_A_LIFT")
                        progress_cb(f"[Stage2 {completed}/{len(todo_s2)} {completed * 100 // len(todo_s2)}%] {c.get('original_name')} -> {lbl} | ETA {eta:.0f}s | ${summary['est_usd']:.2f}")
                    if max_usd > 0 and summary["est_usd"] >= max_usd:
                        stop_event.set()
                        abort_pool = True
                        summary["status"] = "BUDGET_CAP_HIT"
                        summary["error"] = f"Run exceeded --max-usd {max_usd:.2f}"
                        return summary
                    if consec_err >= 4:
                        stop_event.set()
                        abort_pool = True
                        raise RuntimeError("Aborting Stage 2: 4 consecutive Gemini errors")
            finally:
                stop_event.set()
                ex.shutdown(wait=not abort_pool, cancel_futures=abort_pool)

    # --- Stage 3 ---
    if do_stage3:
        todo_s3 = [
            k for k in targets
            if doc["clips"][k].get("is_lift") is True
            and (force or doc["clips"][k].get("stage3_status") != "done")
        ]
        if limit is not None and limit > 0:
            todo_s3 = todo_s3[:limit]
        if todo_s3:
            t0 = time.time()
            consec_err = 0
            completed = 0
            stop_event = threading.Event()
            abort_pool = False
            ex = concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers))
            try:
                futs = {
                    ex.submit(
                        run_stage3_for_clip,
                        client,
                        dict(doc["clips"][k]),
                        root,
                        force_sheet=force,
                        stop_event=stop_event,
                        thinking=stage3_thinking,
                        same_day_context=_build_same_day_context(doc, doc["clips"][k]),
                        all_equip=all_equip,
                    ): k
                    for k in todo_s3
                }
                for fut in concurrent.futures.as_completed(futs):
                    k = futs[fut]
                    try:
                        patch = fut.result()
                    except Exception as exc:
                        patch = {"stage3_status": "error", "stage3_error": str(exc)[:240]}
                    if patch.get("aborted"):
                        continue
                    if patch.get("spend_cap_hit"):
                        stop_event.set()
                        abort_pool = True
                        if progress_cb:
                            progress_cb(f"[Stage3] SPEND_CAP_HIT: {patch.get('spend_cap_error')}")
                        with _MANIFEST_EDIT_LOCK:
                            _commit_clip_patches(doc, {k: {"stage3_status": "pending"}}, root, pops={k: ["stage3_error"]})
                        summary["status"] = "SPEND_CAP_HIT"
                        summary["error"] = patch.get("spend_cap_error")
                        return summary
                    with _MANIFEST_EDIT_LOCK:
                        _commit_clip_patches(doc, {k: patch}, root)
                    _add_usage(summary["tokens"], patch.get("usage_stage3"))
                    summary["est_usd"] = round(summary["est_usd"] + estimate_legacy_cost_usd(STAGE3_MODEL, patch.get("usage_stage3"), batch=False), 6)
                    completed += 1
                    if patch.get("stage3_status") in ("done", "skipped_non_plate"):
                        consec_err = 0
                        summary["stage3_done"] += 1
                    else:
                        consec_err += 1
                        summary["stage3_err"] += 1
                    elapsed = time.time() - t0
                    eta = (elapsed / completed) * (len(todo_s3) - completed) if completed else 0
                    if progress_cb:
                        c = doc["clips"][k]
                        progress_cb(
                            f"[Stage3 {completed}/{len(todo_s3)} {completed * 100 // len(todo_s3)}%] "
                            f"{c.get('original_name')} -> {c.get('estimated_total_lb')} lb "
                            f"({c.get('plate_visibility')}, valid={c.get('solver_valid')}) | ETA {eta:.0f}s | ${summary['est_usd']:.2f}"
                        )
                    if max_usd > 0 and summary["est_usd"] >= max_usd:
                        stop_event.set()
                        abort_pool = True
                        summary["status"] = "BUDGET_CAP_HIT"
                        summary["error"] = f"Run exceeded --max-usd {max_usd:.2f}"
                        return summary
                    if consec_err >= 4:
                        stop_event.set()
                        abort_pool = True
                        raise RuntimeError("Aborting Stage 3: 4 consecutive Gemini errors")
            finally:
                stop_event.set()
                ex.shutdown(wait=not abort_pool, cancel_futures=abort_pool)

    # --- Optional Trim ---
    if do_trim:
        trim_todo: list[tuple[str, dict[str, Any], float | None, float | None]] = []
        for k in targets:
            c = doc["clips"][k]
            if c.get("is_lift") is not True or c.get("review_status") == "non_lift":
                continue
            if not force and c.get("trimmed_rel") and (root / c["trimmed_rel"]).exists():
                continue
            s_sec = c.get("final_start_sec") if c.get("final_start_sec") is not None else c.get("start_sec")
            e_sec = c.get("final_end_sec") if c.get("final_end_sec") is not None else c.get("end_sec")
            trim_todo.append((k, dict(c), s_sec, e_sec))

        summary["trim_hdr"] = 0
        summary["trim_failed"] = 0
        if trim_todo:
            trim_workers = min(2, max(1, workers))
            t0_trim = time.time()

            def _do_trim(item: tuple[str, dict[str, Any], float | None, float | None]) -> tuple[str, dict[str, Any]]:
                k, c_snap, s_sec, e_sec = item
                return k, render_trimmed_clip(c_snap, s_sec, e_sec, root)

            with concurrent.futures.ThreadPoolExecutor(max_workers=trim_workers) as ex:
                for done, (k, tres) in enumerate(ex.map(_do_trim, trim_todo), 1):
                    if tres.get("ok"):
                        _commit_clip_patches(doc, {k: tres}, root)
                        summary["trimmed"] += 1
                        if tres.get("hdr_tonemapped"):
                            summary["trim_hdr"] += 1
                    else:
                        summary["trim_failed"] += 1
                        if progress_cb:
                            progress_cb(f"[Trim ERR] {k}: {tres.get('error', 'unknown')}")
                    if progress_cb and (done == 1 or done % 15 == 0 or done == len(trim_todo)):
                        elapsed = time.time() - t0_trim
                        eta = (elapsed / done) * (len(trim_todo) - done) if done else 0.0
                        pct = (done * 100) // len(trim_todo)
                        progress_cb(
                            f"[Trim {done}/{len(trim_todo)} {pct}%] "
                            f"ok={summary['trimmed']} hdr={summary['trim_hdr']} fail={summary['trim_failed']} "
                            f"| ETA {eta:.0f}s"
                        )

    for c in doc["clips"].values():
        if c.get("is_lift") is True:
            summary["lifts_found"] += 1
        elif c.get("is_lift") is False:
            summary["non_lifts"] += 1
    summary["total_clips"] = len(doc["clips"])
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description="Stages 1b/2/3 Legacy Lift Classifier, Plate Reader & Trimmer")
    ap.add_argument("--root", type=Path, default=DEFAULT_LEGACY_ROOT)
    ap.add_argument("--prep-local", action="store_true", help="Generate thumbs + 5-frame strips locally (0 API calls) & reset spend-cap errors")
    ap.add_argument("--prep-sheets", action="store_true", help="Generate free local 6-panel plate zoom sheets for classified lifts (0 API calls)")
    ap.add_argument("--prep-frames", action="store_true", help="Extract single sharpest full-resolution active-lift frame per lift (0 API calls, no YOLO)")
    ap.add_argument("--prep-sleeve-crops", action="store_true", help="Auto-crop closest loaded barbell sleeves using Gemini Flash (no weight guesses)")
    ap.add_argument("--sbd-singles-only", action="store_true", help="Scope --prep-sleeve-crops to pending Squat/Bench/Deadlift 1-rep singles")
    ap.add_argument("--clean-queue", action="store_true", help="Non-destructively filter ~N dupes, ArmoryCam exports, screen recs, Live Photos & log NOT_A_LIFT")
    ap.add_argument("--stage1b", action="store_true", help="Run recall-first 5-frame contact-strip gym triage")
    ap.add_argument("--stage2", action="store_true")
    ap.add_argument("--stage3", action="store_true")
    ap.add_argument("--batch", action="store_true", help="Submit Stage 2/3 via Gemini Batch API (50%% off)")
    ap.add_argument("--poll-batch", action="store_true", help="Poll pending Gemini Batch jobs and apply completed results")
    ap.add_argument("--trim-all", action="store_true")
    ap.add_argument("--clip-id", default=None)
    ap.add_argument("--limit", type=int, default=None, help="Limit number of clips processed (for pilots/smoke tests)")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--media-res", choices=("low", "medium", "high"), default="low")
    ap.add_argument("--thinking", choices=("low", "medium", "high"), default="medium")
    ap.add_argument("--stage3-thinking", choices=("low", "medium", "high"), default="high")
    ap.add_argument("--video-quality", choices=("short480_4fps", "720p4", "360p2"), default="short480_4fps")
    ap.add_argument("--max-usd", type=float, default=35.0, help="Hard estimated spend ceiling for this run")
    ap.add_argument("--all-equip", action="store_true", help="Run Stage 3 even on cable/machine/bw (disables equipment gating)")
    args = ap.parse_args()

    if args.clean_queue:
        cq = clean_legacy_queue(args.root)
        print(json.dumps(cq, indent=2))
        if not (args.prep_local or args.prep_sheets or args.prep_frames or args.prep_sleeve_crops or args.stage1b or args.stage2 or args.stage3 or args.trim_all or args.batch or args.poll_batch):
            return 0

    if args.prep_local:
        prep_res = prep_local_assets(args.root, progress_cb=lambda m: print(m, flush=True))
        print(json.dumps(prep_res, indent=2))
        if not (args.prep_sheets or args.prep_frames or args.prep_sleeve_crops or args.stage1b or args.stage2 or args.stage3 or args.trim_all or args.batch or args.poll_batch):
            return 0

    if args.prep_frames:
        fr_res = prep_fullres_frames(args.root, workers=max(1, args.workers), force=args.force, progress_cb=lambda m: print(m, flush=True))
        print(json.dumps(fr_res, indent=2))
        if not (args.prep_sheets or args.prep_sleeve_crops or args.stage1b or args.stage2 or args.stage3 or args.trim_all or args.batch or args.poll_batch):
            return 0

    if args.prep_sleeve_crops:
        sc_res = prep_sleeve_crops(
            args.root,
            workers=max(1, args.workers),
            sbd_singles_only=args.sbd_singles_only,
            force=args.force,
            max_usd=args.max_usd,
            progress_cb=lambda m: print(m, flush=True),
        )
        print(json.dumps(sc_res, indent=2))
        if not (args.prep_sheets or args.stage1b or args.stage2 or args.stage3 or args.trim_all or args.batch or args.poll_batch):
            return 0

    if args.prep_sheets:
        sh_res = prep_plate_sheets(args.root, workers=max(1, args.workers), progress_cb=lambda m: print(m, flush=True))
        print(json.dumps(sh_res, indent=2))
        if not (args.stage1b or args.stage2 or args.stage3 or args.trim_all or args.batch or args.poll_batch):
            return 0

    if args.poll_batch:
        pb = poll_batch_jobs(root=args.root, wait=False, progress_cb=lambda m: print(m, flush=True))
        print(json.dumps(pb, indent=2))
        return 0

    if args.batch:
        out: dict[str, Any] = {}
        if args.stage2:
            out["stage2"] = submit_stage2_batch(
                root=args.root,
                limit=args.limit,
                force=args.force,
                media_res=args.media_res,
                thinking=args.thinking,
                video_quality=args.video_quality,
                progress_cb=lambda m: print(m, flush=True),
            )
        if args.stage3:
            out["stage3"] = submit_stage3_batch(
                root=args.root,
                limit=args.limit,
                force=args.force,
                thinking=args.stage3_thinking,
                all_equip=args.all_equip,
                progress_cb=lambda m: print(m, flush=True),
            )
        print(json.dumps(out, indent=2))
        return 0

    res = run_batch(
        root=args.root,
        do_stage1b=args.stage1b or (args.stage2 and not args.clip_id),
        do_stage2=args.stage2,
        do_stage3=args.stage3,
        do_trim=args.trim_all,
        clip_id=args.clip_id,
        limit=args.limit,
        force=args.force,
        workers=args.workers,
        media_res=args.media_res,
        thinking=args.thinking,
        stage3_thinking=args.stage3_thinking,
        video_quality=args.video_quality,
        max_usd=args.max_usd,
        all_equip=args.all_equip,
        progress_cb=lambda m: print(m, flush=True),
    )
    print(json.dumps(res, indent=2))
    if res.get("status") in ("SPEND_CAP_HIT", "BUDGET_CAP_HIT"):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
