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
import concurrent.futures
import json
import os
import re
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
    tare = float(bar_tare_lb) if bar_tare_lb is not None else (STANDARD_BAR_TARE_LB if eq == "bb" else 0.0)

    if vn == "commercial":
        total = tare + 2.0 * sum(raw_plates) if eq in ("bb", "smith") and raw_plates else None
        return {
            "solver_applied": False,
            "solver_valid": False,
            "needs_verify": True,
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

    # Check common illegal tare assumptions (e.g. home Olympic bar = 45 lb)
    tare_ok = True
    notes: list[str] = []
    if eq == "bb" and tare not in (45.0, 20.0, 15.0, 25.0, 35.0, 0.0):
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
        "computed_total_lb": computed,
        "normalized_plates_per_side_lb": sorted(snapped if not invalid else raw_plates, reverse=True),
        "invalid_plates_lb": invalid,
        "suggestions_lb": suggestions,
        "notes": "; ".join(notes) if notes else "valid home-gym stepped iron stack",
    }


def format_plate_math_str(plates_per_side_lb: list[float] | None, bar_tare_lb: float | None, total_lb: float | None) -> str:
    if not plates_per_side_lb:
        return f"{total_lb:g} lb" if total_lb is not None else "unknown"
    tare = bar_tare_lb if bar_tare_lb is not None else 45.0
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


def pick_few_shot_refs(refs: list[dict[str, Any]], equip: str, limit: int = 4) -> list[dict[str, Any]]:
    valid = [r for r in refs if Path(str(r.get("image_path") or "")).exists()]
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
    # Try YOLO11n-pose wrist/shoulder box if available
    model = _get_yolo_pose()
    if model is not None:
        try:
            res = model.predict(frame, verbose=False, imgsz=640, conf=0.25)
            if res and len(res[0].keypoints) > 0:
                kpts = res[0].keypoints.xy[0].cpu().numpy()
                confs = res[0].keypoints.conf[0].cpu().numpy() if res[0].keypoints.conf is not None else None
                # COCO indices: 5=L_sh, 6=R_sh, 9=L_wr, 10=R_wr, 11=L_hip, 12=R_hip
                if equip in ("bb", "smith") and kpts.shape[0] >= 11:
                    l_wr, r_wr = kpts[9], kpts[10]
                    l_sh, r_sh = kpts[5], kpts[6]
                    pts_ok = all((p[0] > 1 and p[1] > 1) for p in (l_wr, r_wr, l_sh, r_sh))
                    if confs is not None:
                        pts_ok = pts_ok and float(confs[5]) > 0.25 and float(confs[6]) > 0.25
                    if pts_ok:
                        sh_span = max(float(abs(r_sh[0] - l_sh[0])), float(w) * 0.14)
                        bar_y = float((l_wr[1] + r_wr[1]) * 0.5)
                        # Extend outward past wrists to grab both loaded sleeves
                        left_x = min(float(l_wr[0]), float(r_wr[0])) - sh_span * 0.9
                        right_x = max(float(l_wr[0]), float(r_wr[0])) + sh_span * 0.9
                        crop_w = int(max(sh_span * 1.4, w * 0.26))
                        crop_h = int(max(sh_span * 1.4, h * 0.26))
                        out: list[tuple[str, np.ndarray]] = []
                        for label, cx in (("L Sleeve", left_x), ("R Sleeve", right_x)):
                            x1 = max(0, min(w - crop_w, int(cx - crop_w * 0.5)))
                            y1 = max(0, min(h - crop_h, int(bar_y - crop_h * 0.5)))
                            x2 = min(w, x1 + crop_w)
                            y2 = min(h, y1 + crop_h)
                            if (x2 - x1) >= 64 and (y2 - y1) >= 64:
                                out.append((label, frame[y1:y2, x1:x2]))
                        if len(out) == 2:
                            return out
                elif equip == "db" and kpts.shape[0] >= 11:
                    l_wr, r_wr = kpts[9], kpts[10]
                    if all(p[0] > 1 and p[1] > 1 for p in (l_wr, r_wr)):
                        cw = int(max(w * 0.24, 180))
                        ch = int(max(h * 0.22, 180))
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
    cw = int(w * 0.44)
    ch = int(h * 0.50)
    y1 = int(h * 0.20)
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
    """Extract 6 sharpest candidate frames across [start_sec, end_sec] and save composite JPEG.

    Top row: 2 sharpest full-body context frames (with timestamps).
    Bottom row: 4 high-resolution sleeve/DB/stack zoomed crops from the top 2 views.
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
        fracs = (0.10, 0.25, 0.45, 0.65, 0.80, 0.92)
        cands: list[tuple[float, float, np.ndarray]] = []
        for f in fracs:
            t = max(0.0, min(max(0.0, dur - 0.05), s + (e - s) * f))
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            ok, frame = cap.read()
            if ok and frame is not None:
                cands.append((_laplacian_sharpness(frame), t, frame))
        if not cands:
            return {"ok": False, "error": "no_frames_read"}

        # Sort sharpest first, while preferring two temporally separated frames for parallax
        cands.sort(key=lambda x: x[0], reverse=True)
        chosen: list[tuple[float, float, np.ndarray]] = [cands[0]]
        for c in cands[1:]:
            if abs(c[1] - chosen[0][1]) >= max(1.0, (e - s) * 0.22):
                chosen.append(c)
                break
        if len(chosen) < 2 and len(cands) >= 2:
            chosen.append(cands[1])

        top_panels = [
            _stamp_label(_fit_panel(fr, 760, 520), f"View {i + 1} @ {t:.1f}s")
            for i, (_, t, fr) in enumerate(chosen)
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
1. Determine `is_lift` (true ONLY if a person is actually performing a strength/resistance training exercise or bodyweight lift). Non-gym videos, cardio-only videos, empty gym footage, or walking/resting only => `is_lift=false`, `verdict="NOT_A_LIFT"`, `ex_id="other"`, `set_count=0`, `sets=[]`.
2. Map the exercise to the SINGLE best canonical `ex_id` from the list below (or `"other"` if genuinely not in the list). Put the plain name in `ex_name_guess`.
3. Determine `equip` (`bb|db|smith|cable|machine|bw|other`).
4. Determine `venue`:
   - `home`: home basement/garage gym (black/grey stepped iron plates, Rogue-style power rack, Smith machine + cable tower, dark rubber mats, concrete/drywall/basement ceiling).
   - `commercial`: clearly a commercial/public gym (branded racks, other gym-goers, rows of matching machines, bumper plates, bright retail lighting).
   - `unknown`: unclear.
5. Apply the uniform ~0.5s trim boundary standard (D067):
   - Barbell, Smith Machine, Cable & Weight-Stack Machines: `start_sec` = ~0.5s before bar/plates/stack first move (unrack or first stack lift); `end_sec` = ~0.5s after they settle completely still.
   - Dumbbells, Pull-Ups, Sit-Ups & Bodyweight: `start_sec` = ~0.5s before Rep 1 motion begins; `end_sec` = ~0.5s after final rep finishes.
   - Keep ALL timestamps strictly within `[0.0, video_duration_sec]`.
   - If the clip is already tight (within ~0.5s of start/end), mark `verdict="CLEAN"`. If 3+ seconds of extra idle/setup/walk-away exist, mark `verdict="TRIM_LOOSE"`. If multiple separate sets with rest breaks appear, mark `verdict="MULTI_SET"` and populate `sets[]`.
6. Count `estimated_reps` accurately (null if not countable or not a lift).
7. Keep `reason` <= 160 chars.

CANONICAL EXERCISES:
"""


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


def run_stage2_for_clip(
    client: Any,
    clip: dict[str, Any],
    exercises: list[dict[str, Any]],
    ex_id_set: set[str],
    root: Path = DEFAULT_LEGACY_ROOT,
    *,
    stop_event: threading.Event | None = None,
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
        dst = Path(td) / f"{src.stem}_720p4.mp4"
        try:
            mp4_bytes, used_fps, used_h = gvr.compress_video_for_referee(src, dst, dur, quality="720p4")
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

    sys_inst = STAGE2_SYSTEM_BASE + _compact_library_prompt_block(exercises)
    prompt = (
        f"Filename: {clip.get('original_name')}\n"
        f"Date: {clip.get('date')}\n"
        f"Video duration: {dur:.2f}s (sampled at {used_fps:g} fps, {used_h}p)\n"
        "Watch the entire clip from 0.0s to the end and classify it."
    )

    cfg_kwargs: dict[str, Any] = {
        "system_instruction": sys_inst,
        "temperature": 0.0,
        "response_mime_type": "application/json",
        "response_schema": STAGE2_SCHEMA,
    }
    if hasattr(types, "MediaResolution"):
        cfg_kwargs["media_resolution"] = types.MediaResolution.MEDIA_RESOLUTION_HIGH
    if hasattr(types, "ThinkingConfig") and hasattr(types, "ThinkingLevel"):
        cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=types.ThinkingLevel.HIGH)

    last_exc: Exception | None = None
    for attempt in range(3):
        if stop_event is not None and stop_event.is_set():
            return {"stage2_status": "pending", "aborted": True}
        try:
            resp = client.models.generate_content(
                model=STAGE2_MODEL,
                contents=[part, prompt],
                config=types.GenerateContentConfig(**cfg_kwargs),
            )
            data = json.loads((resp.text or "").strip())
            usage = _extract_usage(resp)
            is_lift = bool(data.get("is_lift"))
            ex_id = str(data.get("ex_id") or "other").strip()
            if ex_id not in ex_id_set:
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

            return {
                "stage2_status": "done",
                "stage2_model": STAGE2_MODEL,
                "stage2_model_version": getattr(resp, "model_version", None),
                "duration_sec": round(dur, 3),
                "is_lift": is_lift,
                "triage_status": "lift" if is_lift else "non_lift",
                "ex_id": ex_id,
                "ex_name_guess": str(data.get("ex_name_guess") or ex_id),
                "equip": equip,
                "venue": venue,
                "verdict": verdict,
                "set_count": int(data.get("set_count") or (1 if is_lift else 0)),
                "sets": clean_sets,
                "start_sec": s_clamped,
                "end_sec": e_clamped,
                "raw_bounds_clamped": bool(was_clamped),
                "estimated_reps": est_reps,
                "confidence": round(max(0.0, min(1.0, float(data.get("confidence") or 0.0))), 3),
                "reason": str(data.get("reason") or "").replace("\n", " ").strip()[:160],
                "thumb_rel": f"crops/{thumb_path.name}" if thumb_path.exists() else None,
                "video_kb": round(len(mp4_bytes) / 1024.0, 1),
                "sampled_fps": used_fps,
                "usage_stage2": usage,
            }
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

STAGE3_SYSTEM = """You are reading the exact loaded weight in a home-gym lifting video inspection sheet.
The target image shows:
- Top row: 2 sharpest full-body context views at different timestamps (for parallax separating plate rims).
- Bottom row: 4 zoomed high-resolution crops targeting the loaded sleeves / dumbbell heads / cable stack.

Dave's home-gym plate inventory (CRITICAL):
- Standard Olympic barbell empty bar = 45 lb.
- Stepped-diameter black/grey iron plates (each denomination is visibly smaller!):
  * 45 lb = LARGEST full-size plate
  * 25 lb = clearly smaller step down from 45
  * 10 lb = small plate
  * 5 lb = very small plate
  * NO 35 lb plates exist in Dave's home gym! Do NOT guess 35 lb plates at home.
- Fractional micro-plates:
  * 2.5 lb = BRIGHT GREEN (or tiny iron on older pre-upgrade clips)
  * 1.25 lb = WHITE (only ever white!)
- Assume symmetric barbell loading: `total = bar_tare_lb + 2 * sum(plates_per_side_lb)`.
- For dumbbells: report the weight of ONE dumbbell in `estimated_total_lb` and `per_hand_lb` (standard 5–100 lb increments).
- For bodyweight exercises (pull-up/chin-up/dip with no added belt weight): `estimated_total_lb = 0`.
- For cables / machines: read the pin position / stack number if visible; otherwise null with `visibility="occluded"`.
- If the scene is clearly a commercial gym (not Dave's home gym), set `venue_check="commercial"`.

If labeled reference images from Dave's own gym are provided first, match plate diameters, thicknesses, and colors strictly against those references.
Return strictly JSON matching the schema. Keep `reason` <= 160 chars."""


def run_stage3_for_clip(
    client: Any,
    clip: dict[str, Any],
    root: Path = DEFAULT_LEGACY_ROOT,
    *,
    force_sheet: bool = False,
    stop_event: threading.Event | None = None,
) -> dict[str, Any]:
    from google.genai import types  # type: ignore

    if stop_event is not None and stop_event.is_set():
        return {"stage3_status": "pending", "aborted": True}

    if not clip.get("is_lift"):
        return {"stage3_status": "skipped_non_lift"}

    src = Path(str(clip["raw_path"]))
    if not src.exists():
        return {"stage3_status": "error", "stage3_error": "raw_file_missing"}

    dur = float(clip.get("duration_sec") or gvr.probe_duration(src))
    s_sec = float(clip["start_sec"]) if clip.get("start_sec") is not None else 0.0
    e_sec = float(clip["end_sec"]) if clip.get("end_sec") is not None else dur
    equip = str(clip.get("equip") or "other")
    venue = str(clip.get("venue") or "unknown")
    ex_name = str(clip.get("ex_name_guess") or clip.get("ex_id") or "Lift")

    sheet_path = root / "crops" / f"{clip['clip_id']}_plates.jpg"
    if force_sheet or not sheet_path.exists():
        info = build_plate_inspection_sheet(src, sheet_path, start_sec=s_sec, end_sec=e_sec, equip=equip)
        if not info.get("ok"):
            return {"stage3_status": "error", "stage3_error": str(info.get("error") or "sheet_failed")}

    contents: list[Any] = []
    # Optional few-shot labeled reference bank
    refs = pick_few_shot_refs(load_plate_refs(root), equip=equip, limit=4)
    if refs:
        contents.append("Labeled reference images from Dave's own home gym (match these exact plate sizes/colors):")
        for idx, ref in enumerate(refs, 1):
            rp = Path(str(ref["image_path"]))
            contents.append(types.Part.from_bytes(data=rp.read_bytes(), mime_type="image/jpeg"))
            lbl = f"REF {idx}: {ref.get('ex_name', ref.get('equip', ''))} — {ref.get('weight_lb')} lb"
            if ref.get("plates_per_side_lb"):
                lbl += f" (per side: {ref['plates_per_side_lb']})"
            contents.append(lbl)

    contents.append("TARGET CLIP TO READ:")
    contents.append(types.Part.from_bytes(data=sheet_path.read_bytes(), mime_type="image/jpeg"))
    contents.append(
        f"Exercise: {ex_name} (equip={equip})\n"
        f"Date: {clip.get('date')}\n"
        f"Prior venue guess: {venue}\n"
        "Count plates carefully on BOTH sides (or read DB/stack/BW load) and return exact JSON."
    )

    cfg_kwargs: dict[str, Any] = {
        "system_instruction": STAGE3_SYSTEM,
        "temperature": 0.0,
        "response_mime_type": "application/json",
        "response_schema": STAGE3_SCHEMA,
    }
    if hasattr(types, "MediaResolution"):
        cfg_kwargs["media_resolution"] = types.MediaResolution.MEDIA_RESOLUTION_HIGH
    if hasattr(types, "ThinkingConfig") and hasattr(types, "ThinkingLevel"):
        cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=types.ThinkingLevel.HIGH)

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
            vcheck = str(data.get("venue_check") or venue).lower().strip()
            if vcheck not in VALID_VENUES:
                vcheck = venue
            eff_venue = vcheck if vcheck != "unknown" else venue

            plates_raw = data.get("plates_per_side_lb") or []
            bar_tare = data.get("bar_tare_lb")
            solver = solve_home_gym_plates(plates_raw, bar_tare, equip, eff_venue)

            est_total = data.get("estimated_total_lb")
            if equip in ("bb", "smith") and solver.get("solver_applied") and solver.get("solver_valid") and solver.get("computed_total_lb") is not None:
                est_total = solver["computed_total_lb"]

            vis = str(data.get("visibility") or "partial").lower().strip()
            if vis not in VALID_VISIBILITY:
                vis = "partial"

            return {
                "stage3_status": "done",
                "stage3_model": STAGE3_MODEL,
                "stage3_model_version": getattr(resp, "model_version", None),
                "refs_used": len(refs),
                "venue": eff_venue,
                "estimated_total_lb": round(float(est_total), 2) if est_total is not None else None,
                "bar_tare_lb": round(float(bar_tare), 2) if bar_tare is not None else None,
                "plates_per_side_lb": solver["normalized_plates_per_side_lb"],
                "per_hand_lb": round(float(data["per_hand_lb"]), 2) if data.get("per_hand_lb") is not None else None,
                "plate_visibility": vis,
                "plate_confidence": round(max(0.0, min(1.0, float(data.get("confidence") or 0.0))), 3),
                "plate_reason": str(data.get("reason") or "").replace("\n", " ").strip()[:160],
                "plate_crop_rel": f"crops/{sheet_path.name}",
                "plate_math_str": format_plate_math_str(solver["normalized_plates_per_side_lb"], bar_tare, est_total),
                "solver_valid": bool(solver["solver_valid"]),
                "solver_notes": str(solver.get("notes") or ""),
                "solver_suggestions_lb": solver.get("suggestions_lb") or [],
                "needs_verify": bool(solver.get("needs_verify") or vis != "clear" or float(data.get("confidence") or 0.0) < 0.78),
                "usage_stage3": usage,
            }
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


def render_trimmed_clip(
    clip: dict[str, Any],
    start_sec: float | None,
    end_sec: float | None,
    root: Path = DEFAULT_LEGACY_ROOT,
) -> dict[str, Any]:
    """Render a non-destructive trimmed MP4 into ``trimmed/<YYYY-MM-DD>/``."""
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

    if already_tight and src.suffix.lower() == ".mp4":
        cmd = [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src),
            "-c", "copy",
            "-movflags", "+faststart",
            str(tmp_path),
        ]
        mode = "stream_copy"
    else:
        use_nvenc = _nvenc_available(ffmpeg_bin)
        vcodec = (
            ["-c:v", "h264_nvenc", "-preset", "p7", "-cq", "17", "-pix_fmt", "yuv420p"]
            if use_nvenc
            else ["-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p"]
        )
        cmd = [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{s:.3f}",
            "-i", str(src),
            "-t", f"{max(0.5, e - s):.3f}",
            *vcodec,
            "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart",
            str(tmp_path),
        ]
        mode = "nvenc_reencode" if use_nvenc else "x264_reencode"

    res = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
    if res.returncode != 0 and mode == "nvenc_reencode":
        # Clean automatic CPU fallback if NVENC fails on unusual phone profile/rotation
        cmd_fb = [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{s:.3f}",
            "-i", str(src),
            "-t", f"{max(0.5, e - s):.3f}",
            "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart",
            str(tmp_path),
        ]
        res = subprocess.run(cmd_fb, capture_output=True, text=True, timeout=180, check=False)
        mode = "x264_fallback"

    if res.returncode != 0 or not tmp_path.exists():
        tmp_path.unlink(missing_ok=True)
        return {"ok": False, "error": (res.stderr or "ffmpeg_failed")[-240:]}

    os.replace(tmp_path, out_path)
    out_probe = ltp.probe_video_metadata(out_path)
    return {
        "ok": True,
        "mode": mode,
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


def run_batch(
    *,
    root: Path = DEFAULT_LEGACY_ROOT,
    do_stage1b: bool = True,
    do_stage2: bool = True,
    do_stage3: bool = True,
    do_trim: bool = False,
    clip_id: str | None = None,
    force: bool = False,
    workers: int = 3,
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
        "tokens": {"prompt": 0, "thoughts": 0, "output": 0, "total": 0},
    }

    # --- Stage 1b: Recall-first 5-frame contact-strip triage (parallel) ---
    if do_stage1b:
        todo_1b = [
            k for k in targets
            if (force or (doc["clips"][k].get("stage1b_status") != "done" and doc["clips"][k].get("stage2_status") != "done"))
        ]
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
                            f"{doc['clips'][k].get('original_name')} -> {tag} | ETA {eta:.0f}s"
                        )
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
        if todo_s2:
            t0 = time.time()
            consec_err = 0
            completed = 0
            stop_event = threading.Event()
            abort_pool = False
            ex = concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers))
            try:
                futs = {
                    ex.submit(run_stage2_for_clip, client, dict(doc["clips"][k]), exercises, ex_id_set, root, stop_event=stop_event): k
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
                        lbl = f"{c.get('ex_id')} ({c.get('estimated_reps')}r {c.get('verdict')})" if c.get("is_lift") else "NOT_A_LIFT"
                        progress_cb(f"[Stage2 {completed}/{len(todo_s2)} {completed * 100 // len(todo_s2)}%] {c.get('original_name')} -> {lbl} | ETA {eta:.0f}s")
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
        if todo_s3:
            t0 = time.time()
            consec_err = 0
            completed = 0
            stop_event = threading.Event()
            abort_pool = False
            ex = concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers))
            try:
                futs = {
                    ex.submit(run_stage3_for_clip, client, dict(doc["clips"][k]), root, force_sheet=force, stop_event=stop_event): k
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
                    completed += 1
                    if patch.get("stage3_status") == "done":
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
                            f"({c.get('plate_visibility')}, valid={c.get('solver_valid')}) | ETA {eta:.0f}s"
                        )
                    if consec_err >= 4:
                        stop_event.set()
                        abort_pool = True
                        raise RuntimeError("Aborting Stage 3: 4 consecutive Gemini errors")
            finally:
                stop_event.set()
                ex.shutdown(wait=not abort_pool, cancel_futures=abort_pool)

    # --- Optional Trim ---
    if do_trim:
        for k in targets:
            c = doc["clips"][k]
            if not c.get("is_lift"):
                continue
            if not force and c.get("trimmed_rel") and (root / c["trimmed_rel"]).exists():
                continue
            s_sec = c.get("final_start_sec") if c.get("final_start_sec") is not None else c.get("start_sec")
            e_sec = c.get("final_end_sec") if c.get("final_end_sec") is not None else c.get("end_sec")
            tres = render_trimmed_clip(c, s_sec, e_sec, root)
            if tres.get("ok"):
                _commit_clip_patches(doc, {k: tres}, root)
                summary["trimmed"] += 1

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
    ap.add_argument("--stage1b", action="store_true", help="Run recall-first 5-frame contact-strip gym triage")
    ap.add_argument("--stage2", action="store_true")
    ap.add_argument("--stage3", action="store_true")
    ap.add_argument("--trim-all", action="store_true")
    ap.add_argument("--clip-id", default=None)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()

    if args.prep_local:
        prep_res = prep_local_assets(args.root, progress_cb=lambda m: print(m, flush=True))
        print(json.dumps(prep_res, indent=2))
        if not (args.stage1b or args.stage2 or args.stage3 or args.trim_all):
            return 0

    res = run_batch(
        root=args.root,
        do_stage1b=args.stage1b or (args.stage2 and not args.clip_id),
        do_stage2=args.stage2,
        do_stage3=args.stage3,
        do_trim=args.trim_all,
        clip_id=args.clip_id,
        force=args.force,
        workers=args.workers,
        progress_cb=lambda m: print(m, flush=True),
    )
    print(json.dumps(res, indent=2))
    if res.get("status") == "SPEND_CAP_HIT":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
