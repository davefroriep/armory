"""Overnight Post-Workout Auto-Clipper & Exercise Link Audit for The Armory.

Runs at 02:45 AM daily via Windows Scheduled Task (`ArmoryClipNightlyAudit`):
  1. Smart-skips rest / non-strength days (zero GPU work, zero morning alert).
  2. Reads Armory Fit backup (`armory-fit-YYYY-MM-DD.json` + `armory-fit-latest.json`
     taking latest as authoritative), `S:\\ArmoryCam\\clips\\index.jsonl`, and
     `S:\\ArmoryCam\\audits\\missed_autoclips.jsonl`.
  3. Audits every completed set of every exercise for that day:
     - `MISSING_CLIP`: completed set has no linked clip or file missing on disk.
     - `BOGUS_NON_LIFT`: GPU YOLO11n-Pose + bar_tracker find no valid lift / stationary
       work inside the clip (catches walking around, sitting idle, typing at OptiPlex, etc.).
     - `CUT_SHORT`: detected reps are well below logged reps and motion touches
       the clip boundary (`<= 0.25s` from start or end), catching clipped first/last reps.
     - `OVERLAP`: duplicate clip filename or >= 3s overlapping tape window on the same camera.
     - `TRIM_LOOSE`: valid lift found, but `leadDeadSec >= 4.5s` or `tailDeadSec >= 3.5s`.
     - `OK`: crisp, verified exercise clip.
  4. Renders 5-frame visual proof strips AND 720px posters into
     `S:\\ArmoryCam\\audits\\clip_proofs\\` for EVERY resolved clip (including `OK`).
  5. Writes `S:\\ArmoryCam\\audits\\YYYY-MM-DD_clip_audit.{json,md}` and optionally
     queues `pending_morning_clip_notify.json` for 07:32 AM `ntfy` delivery (`--deliver-pending`).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import gc
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any

import cv2
import numpy as np

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

try:
    from . import backfill_manager as bm  # noqa: E402
    from . import bar_tracker as bt  # noqa: E402
    from . import clip_analytics as ca  # noqa: E402
    from . import lift_detector as ld  # noqa: E402
    from . import lift_linker as ll  # noqa: E402
    from . import pose_calibration as pc  # noqa: E402
except ImportError:
    import backfill_manager as bm  # noqa: E402
    import bar_tracker as bt  # noqa: E402
    import clip_analytics as ca  # noqa: E402
    import lift_detector as ld  # noqa: E402
    import lift_linker as ll  # noqa: E402
    import pose_calibration as pc  # noqa: E402

DEFAULT_ROOT = Path(r"S:\ArmoryCam")
DEFAULT_BACKUP_DIR = Path(r"J:\My Drive\Backups\ArmoryFit Backup")
DEFAULT_NTFY_SCRIPT = Path(r"C:\Users\davef\.gemini\config\skills\ntfy-alerts\scripts\send_ntfy.py")
DEFAULT_LAN_BASE = "http://192.168.1.152:8766"
DEFAULT_NTFY_TOPIC = "FroriepAntigravity"

_TIME_HOLD_IDS = {"triceps-isometric-hold", "dead-hang"}
_UNILATERAL_KEYS = (
    "bulgarian",
    "split-squat",
    "split squat",
    "single-arm",
    "single-leg",
    "one-arm",
    "lunge",
)
_KG_TO_LB = 2.20462262


def _local_day(ms: int | float) -> str:
    return datetime.fromtimestamp(float(ms) / 1000.0).strftime("%Y-%m-%d")


def _safe_slug(s: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", str(s or "").strip()).strip("_")
    return cleaned or "clip"


def _normalize_clip_url(lan_url: str, rel_fallback: str) -> str:
    raw = str(lan_url or "").strip()
    if "/clips/" in raw:
        tail = raw.split("/clips/", 1)[1].lstrip("/\\").replace("\\", "/")
        if tail:
            return f"/clips/{tail}"
    if raw.startswith("/api/clips/audits/review-clip/"):
        return raw
    return rel_fallback


def _is_unilateral_ex(ex_id: str, ex_name: str) -> bool:
    hay = f"{ex_id} {ex_name}".lower()
    return any(k in hay for k in _UNILATERAL_KEYS)


def _default_camera_for_ex(ex_id: str, ex_name: str) -> str:
    """Resolve canonical camera matching `src/lifts/logic.ts:defaultCamsForExercise`."""
    ex_low = f"{ex_id} {ex_name}".lower()
    if any(k in ex_low for k in ("rear-delt", "rear delt", "reverse-pec", "reverse pec")):
        return "Rack Cam"
    if "chest-fly" in ex_low or "fly machine" in ex_low or (
        ("pec-deck" in ex_low or "pec deck" in ex_low or re.search(r"\bfly\b", ex_low))
        and "cable" not in ex_low
        and "dumbbell" not in ex_low
        and "machine" in ex_low
    ):
        return "Fly Machine Cam"
    if any(k in ex_low for k in ("c-mwvgpumaysu", "leg-machine", "leg machine", "leg-extension", "leg extension", "leg-curl", "leg curl")):
        return "Leg Machine Cam"
    if "pull-up" in ex_low or "pull up" in ex_low or "pullup" in ex_low or "chin-up" in ex_low or "chin up" in ex_low or "chinup" in ex_low or "standing-calf-raise" in ex_low or "standing calf" in ex_low or "smith" in ex_low:
        return "Smith Cam"
    return "Rack Cam"


def _load_backup_doc(backup_dir: Path, target_date: str) -> dict[str, Any] | None:
    """Merge target-date snapshot with armory-fit-latest.json, letting latest win."""
    candidates = [
        backup_dir / f"armory-fit-{target_date}.json",
        backup_dir / "armory-fit-latest.json",
    ]
    merged: dict[str, Any] | None = None
    sessions_by_id: dict[str, dict[str, Any]] = {}
    videos_by_id: dict[str, dict[str, Any]] = {}
    exercises_by_id: dict[str, dict[str, Any]] = {}
    for p in candidates:
        if not p.is_file():
            continue
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if merged is None:
            merged = dict(doc)
        else:
            # Preserve latest top-level scalar metadata while overwriting merged collections below
            merged.update(doc)
        for s in doc.get("sessions") or []:
            if isinstance(s, dict) and s.get("id"):
                sessions_by_id[str(s["id"])] = s
        for v in doc.get("videos") or []:
            if isinstance(v, dict) and v.get("id"):
                videos_by_id[str(v["id"])] = v
        for ex in doc.get("exercises") or []:
            if isinstance(ex, dict) and ex.get("id"):
                exercises_by_id[str(ex["id"])] = ex
    if merged is None:
        return None
    merged["sessions"] = list(sessions_by_id.values())
    merged["videos"] = list(videos_by_id.values())
    merged["exercises"] = list(exercises_by_id.values())
    return merged


def _load_clip_index(clips_root: Path) -> dict[str, dict[str, Any]]:
    idx_path = clips_root / "index.jsonl"
    out: dict[str, dict[str, Any]] = {}
    if not idx_path.is_file():
        return out
    for line in idx_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            fn = str(row.get("fileName") or "").strip()
            if fn:
                out[fn] = row
        except Exception:
            continue
    return out


def _load_missed_autoclips(audits_dir: Path, target_date: str) -> list[dict[str, Any]]:
    p = audits_dir / "missed_autoclips.jsonl"
    if not p.is_file():
        return []
    out: list[dict[str, Any]] = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            set_at = row.get("setAtMs")
            ts_str = str(row.get("ts") or "")
            day = _local_day(set_at) if isinstance(set_at, (int, float)) else ts_str[:10]
            if day == target_date:
                out.append(row)
        except Exception:
            continue
    return out


def _resolve_clip_path(clips_root: Path, vmeta: dict[str, Any], target_date: str) -> Path | None:
    lan_url = str(vmeta.get("lanUrl") or "").strip()
    file_name = str(vmeta.get("fileName") or "").strip()
    if "/clips/" in lan_url:
        rel = lan_url.split("/clips/", 1)[1].lstrip("/\\")
        cand = clips_root / Path(rel)
        if cand.is_file():
            return cand
    if file_name:
        for d in (target_date, _local_day(vmeta.get("clipStartMs") or vmeta.get("ms") or 0)):
            if d:
                cand = clips_root / d / file_name
                if cand.is_file():
                    return cand
        for sub in clips_root.glob(f"*/{file_name}"):
            if sub.is_file():
                return sub
    return None


def _station_for_clip(ex_id: str, camera: str) -> str | None:
    cam = (camera or "").strip().lower()
    ex = (ex_id or "").strip().lower()
    if "fly machine" in cam:
        return "chest_fly_cam"
    if "leg machine" in cam:
        return "leg_machine"
    if any(k in ex for k in ("pulldown", "pushdown", "cable", "face-pull", "crunch")):
        if "smith cam" in cam:
            return "marcy_cable_stack"
        if "leg machine" in cam:
            return "marcy_cable_stack_leg"
        if "rack cam" in cam or not cam:
            return "cable_stack"
    if "smith" in ex or "calf-raise" in ex or "bulgarian" in ex:
        if "smith cam" in cam:
            return "smith_bar"
    if any(k in ex for k in ("deadlift", "squat", "bench-press", "row", "overhead-press")):
        if "smith cam" in cam:
            return "smith_bar"
        if "rack cam" in cam:
            return "rack_barbell"
    return None


def _render_proof_strip(
    video_path: Path,
    out_jpg: Path,
    status: str,
    title_line: str,
    suggest_range: tuple[float, float] | None = None,
) -> bool:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return False
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        if fps <= 1.0 or fps > 120.0:
            fps = 25.0
        nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        dur = (nf / fps) if nf > 0 else 0.0
        if nf < 5 or dur <= 0.5:
            return False
        tiles: list[np.ndarray] = []
        for frac in (0.05, 0.25, 0.50, 0.75, 0.94):
            fi = min(max(0, int(round(frac * (nf - 1)))), nf - 1)
            cap.set(cv2.CAP_PROP_POS_FRAMES, fi)
            ok, fr = cap.read()
            if not ok or fr is None:
                continue
            h, w = fr.shape[:2]
            tw = max(140, int(round(240 * w / max(1, h))))
            tile = cv2.resize(fr, (tw, 240), interpolation=cv2.INTER_AREA)
            t_s = fi / fps
            in_keep = suggest_range is not None and (suggest_range[0] <= t_s <= suggest_range[1])
            if in_keep:
                col = (80, 230, 120)
            elif status == "BOGUS_NON_LIFT":
                col = (60, 80, 240)
            elif status in ("CUT_SHORT", "OVERLAP"):
                col = (40, 150, 250)
            else:
                col = (40, 190, 250)
            cv2.rectangle(tile, (0, 0), (tw - 1, 239), col, 3)
            cv2.putText(tile, f"{t_s:.1f}s", (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, col, 2)
            tiles.append(tile)
        if not tiles:
            return False
        strip = np.hstack(tiles)
        bar = np.zeros((34, strip.shape[1], 3), dtype=np.uint8)
        bar[:, :] = (16, 24, 38)
        cv2.putText(bar, title_line[:110], (10, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (235, 242, 250), 1)
        out = np.vstack([bar, strip])
        out_jpg.parent.mkdir(parents=True, exist_ok=True)
        return bool(cv2.imwrite(str(out_jpg), out, [int(cv2.IMWRITE_JPEG_QUALITY), 84]))
    finally:
        cap.release()


def _render_poster_frame(
    video_path: Path,
    out_jpg: Path,
    suggest_range: tuple[float, float] | None = None,
) -> bool:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return False
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        if fps <= 1.0 or fps > 120.0:
            fps = 25.0
        nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        dur = (nf / fps) if nf > 0 else 0.0
        if nf < 2 or dur <= 0.2:
            return False
        if suggest_range is not None and suggest_range[1] > suggest_range[0]:
            target_s = 0.5 * (suggest_range[0] + suggest_range[1])
            target_s = min(max(0.1, target_s), max(0.1, dur - 0.1))
            fi = min(max(0, int(round(target_s * fps))), nf - 1)
        else:
            fi = min(max(0, int(round(0.35 * (nf - 1)))), nf - 1)
        cap.set(cv2.CAP_PROP_POS_FRAMES, fi)
        ok, fr = cap.read()
        if not ok or fr is None:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, fr = cap.read()
        if not ok or fr is None:
            return False
        h, w = fr.shape[:2]
        if w > 720:
            nh = max(120, int(round(720 * h / max(1, w))))
            fr = cv2.resize(fr, (720, nh), interpolation=cv2.INTER_AREA)
        out_jpg.parent.mkdir(parents=True, exist_ok=True)
        return bool(cv2.imwrite(str(out_jpg), fr, [int(cv2.IMWRITE_JPEG_QUALITY), 85]))
    finally:
        cap.release()


def _probe_clip_dur(video_path: Path) -> float:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return 0.0
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        return round(nf / fps, 2) if fps > 0 and nf > 0 else 0.0
    finally:
        cap.release()


def check_cut_short_and_boundaries(
    *,
    status: str,
    clip_dur_sec: float,
    suggest_start_sec: float | None,
    suggest_end_sec: float | None,
    reps_detected: float,
    logged_reps: float | int | None,
    is_unilateral: bool = False,
    is_hold: bool = False,
    unilateral_mode: str | None = None,
    started_mid_rep: bool = False,
    ended_mid_rep: bool = False,
    mid_rep_checked: bool = False,
) -> tuple[str, list[str], str | None]:
    """Check whether a lift runs against a clip boundary or starts/ends mid-rep with a rep deficit."""
    boundary_flags: list[str] = []
    if suggest_start_sec is not None and suggest_end_sec is not None and clip_dur_sec >= 4.0:
        if float(suggest_start_sec) <= 0.25 or started_mid_rep:
            boundary_flags.append("touches_start")
        if (float(clip_dur_sec) - float(suggest_end_sec)) <= 0.25 or ended_mid_rep:
            boundary_flags.append("touches_end")

    expected_total: float | None = None
    if logged_reps is not None and float(logged_reps) > 0:
        if unilateral_mode == "single_leg":
            expected_total = float(logged_reps)
        elif unilateral_mode == "both_legs" or is_unilateral:
            expected_total = float(logged_reps) * 2.0
        else:
            expected_total = float(logged_reps)

    has_mid_cut = bool(started_mid_rep or ended_mid_rep)
    touches_end = "touches_end" in boundary_flags
    min_deficit = 1.5 if has_mid_cut else (2.0 if (not mid_rep_checked or touches_end) else 3.0)

    if (
        status in ("OK", "TRIM_LOOSE")
        and not is_hold
        and expected_total is not None
        and reps_detected > 0.0
        and (reps_detected + min_deficit <= expected_total)
        and (has_mid_cut or boundary_flags)
    ):
        touches_s = started_mid_rep or ("touches_start" in boundary_flags)
        touches_e = ended_mid_rep or ("touches_end" in boundary_flags)
        if touches_s and not touches_e:
            msg = (
                f"Clip may have started mid-set — counted {reps_detected:g} reps vs "
                f"{expected_total:g} logged (tap ⏪ ±15s Tape to check start)"
            )
        elif touches_e and not touches_s:
            msg = (
                f"Clip may have ended early — counted {reps_detected:g} reps vs "
                f"{expected_total:g} logged (tap ⏪ ±15s Tape to check end)"
            )
        else:
            msg = (
                f"Clip may be cut off at start/end — counted {reps_detected:g} reps vs "
                f"{expected_total:g} logged (tap ⏪ ±15s Tape to check)"
            )
        return "CUT_SHORT", boundary_flags, msg
    return status, boundary_flags, None


def apply_overlap_checks(audited_sets: list[dict[str, Any]]) -> int:
    """Detect duplicate filenames or >= 3s overlapping tape windows within the same session."""
    n = len(audited_sets)
    new_overlap_promotions = 0
    overlaps_by_idx: dict[int, list[str]] = {}

    for i in range(n):
        a = audited_sets[i]
        if a.get("status") == "MISSING_CLIP":
            continue
        fn_a = str(a.get("fileName") or "").strip()
        cam_a = str(a.get("camera") or "").strip().lower()
        s_a = a.get("clipStartMs")
        e_a = a.get("clipEndMs")
        for j in range(i + 1, n):
            b = audited_sets[j]
            if b.get("status") == "MISSING_CLIP":
                continue
            if str(a.get("sessionId") or "") != str(b.get("sessionId") or ""):
                continue
            fn_b = str(b.get("fileName") or "").strip()
            cam_b = str(b.get("camera") or "").strip().lower()
            s_b = b.get("clipStartMs")
            e_b = b.get("clipEndMs")

            same_file = bool(fn_a and fn_b and fn_a == fn_b)
            same_cam_window = (
                bool(cam_a and cam_b and cam_a == cam_b)
                and isinstance(s_a, (int, float))
                and isinstance(e_a, (int, float))
                and isinstance(s_b, (int, float))
                and isinstance(e_b, (int, float))
                and (min(int(e_a), int(e_b)) - max(int(s_a), int(s_b))) >= 3000
            )
            if same_file or same_cam_window:
                lbl_b = f"{b.get('exName', '')} {b.get('setLabel', '')}".strip()
                lbl_a = f"{a.get('exName', '')} {a.get('setLabel', '')}".strip()
                overlaps_by_idx.setdefault(i, [])
                overlaps_by_idx.setdefault(j, [])
                if lbl_b and lbl_b not in overlaps_by_idx[i]:
                    overlaps_by_idx[i].append(lbl_b)
                if lbl_a and lbl_a not in overlaps_by_idx[j]:
                    overlaps_by_idx[j].append(lbl_a)

    for idx, partners in overlaps_by_idx.items():
        row = audited_sets[idx]
        partner_txt = ", ".join(partners)
        row["overlapWith"] = partners
        warnings = list(row.get("warnings") or [])
        warn_msg = f"Overlaps {partner_txt}"
        if warn_msg not in warnings:
            warnings.append(warn_msg)
        row["warnings"] = warnings
        if row.get("status") == "OK":
            row["status"] = "OVERLAP"
            row["reason"] = warn_msg
            new_overlap_promotions += 1
    return new_overlap_promotions


def audit_single_clip(
    video_path: Path,
    *,
    ex_id: str,
    camera: str,
    ex_name: str,
    logged_reps: float | int | None = None,
    is_unilateral: bool | None = None,
    use_logged_reps_prior: bool = True,
    cal_profile: dict[str, Any] | None = None,
    use_nvdec: bool = True,
) -> dict[str, Any]:
    """Run GPU YOLO-Pose + station bar/cable tracker on a saved clip and classify its quality."""
    dur_s = _probe_clip_dur(video_path)
    if dur_s < 2.0:
        return {
            "status": "BOGUS_NON_LIFT",
            "clipDurSec": dur_s,
            "repsDetected": 0.0,
            "boundaryFlags": [],
            "warnings": [],
            "reason": "Clip unreadable or < 2s",
            "detector": "probe",
        }

    is_hold = ex_id in _TIME_HOLD_IDS
    unilat = _is_unilateral_ex(ex_id, ex_name) if is_unilateral is None else bool(is_unilateral)
    exp_reps = float(logged_reps) if (not is_hold and use_logged_reps_prior and logged_reps is not None and float(logged_reps) >= 2.0) else None
    hold_sec_prior = float(logged_reps) if (is_hold and use_logged_reps_prior and logged_reps is not None and float(logged_reps) >= 10.0) else None
    station = _station_for_clip(ex_id, camera)
    ex_hay = f"{ex_id} {ex_name}".lower()
    is_bench = "bench" in ex_hay
    is_situp = (
        station == "leg_machine"
        or "leg machine" in (camera or "").lower()
        or any(k in ex_hay for k in ("sit-up", "sit up", "situp", "crunch"))
    )

    prefer_pose_first = (station == "chest_fly_cam")

    bar_res: dict[str, Any] | None = None
    if station and not is_hold and not is_situp and not prefer_pose_first:
        try:
            bar_res = bt.detect_bar_lift_bounds(
                video_path,
                station,
                use_nvdec=use_nvdec,
                expected_reps=exp_reps,
                is_unilateral=unilat,
                is_bench=is_bench,
            )
        except Exception:
            bar_res = None

    situp_blk: dict[str, Any] | None = None
    if is_situp and not is_hold:
        try:
            situp_blk = ld.detect_situp_pose_bounds(
                video_path,
                expected_reps=exp_reps,
                cal_profile=cal_profile,
            )
        except Exception:
            situp_blk = None

    weak_cable_track = (
        station == "cable_stack"
        and bar_res is not None
        and float(bar_res.get("strokePx") or 0.0) < 18.0
    )

    pose_blk: dict[str, Any] | None = None
    if (bar_res is None or weak_cable_track) and situp_blk is None:
        try:
            pose_blk = ld.detect_lift_bounds_in_video(
                video_path,
                sample_hz=2.5,
                expected_reps=exp_reps,
                is_unilateral=unilat,
                cal_profile=cal_profile,
                logged_hold_sec=hold_sec_prior,
            )
        except Exception:
            pose_blk = None

    if bar_res is None and pose_blk is None and prefer_pose_first and station and not is_hold and not is_situp:
        try:
            bar_res = bt.detect_bar_lift_bounds(
                video_path,
                station,
                use_nvdec=use_nvdec,
                expected_reps=exp_reps,
                is_unilateral=unilat,
                is_bench=is_bench,
            )
        except Exception:
            bar_res = None

    if weak_cable_track and bar_res is not None and pose_blk is not None:
        pose_reps = float(pose_blk.get("repCount") or 0.0)
        bar_reps = float(bar_res.get("repCount") or 0.0)
        pose_conf = float(pose_blk.get("blindConfidence") or pose_blk.get("repConfidence") or 0.0)
        if pose_reps >= 4.0 and pose_conf >= 0.78 and (
            pose_reps >= bar_reps + 2.0
            or float(pose_blk.get("durationSec") or 0.0) >= 1.25 * float(bar_res.get("durationSec") or 0.0)
        ):
            bar_res = None

    db_pose_blk: dict[str, Any] | None = None
    is_db_move = any(k in ex_hay for k in ("dumbbell", "db ", "lateral-raise", "curl", "rear-delt"))
    if bar_res is None and situp_blk is None and pose_blk is None and is_db_move:
        try:
            db_sets = bt.detect_pose_rep_sets(
                video_path,
                min_reps=2.0,
                expected_reps=exp_reps,
                is_unilateral=unilat,
            )
            if db_sets:
                db_pose_blk = max(db_sets, key=lambda s: float(s.get("durationSec") or 0.0))
        except Exception:
            db_pose_blk = None

    chosen: dict[str, Any] | None = None
    detector = "none"
    if bar_res and float(bar_res.get("repCount") or 0.0) >= 2.5:
        chosen = bar_res
        detector = "bar_marker" if bar_res.get("markerUsed") else f"flow:{station}"
    elif situp_blk:
        chosen = situp_blk
        detector = "pose_situp:sh_y"
    elif pose_blk:
        chosen = pose_blk
        detector = f"pose_v2:{pose_blk.get('posture', 'dynamic')}"
    elif db_pose_blk:
        chosen = db_pose_blk
        detector = "pose_db:wrist"

    if chosen is None:
        return {
            "status": "BOGUS_NON_LIFT",
            "clipDurSec": dur_s,
            "repsDetected": 0.0,
            "boundaryFlags": [],
            "warnings": [],
            "detector": "none",
            "reason": "No lifting reps or hold detected (likely walk-by or idle setup).",
        }

    if is_hold:
        if float(chosen.get("durationSec") or 0.0) < 12.0:
            return {
                "status": "BOGUS_NON_LIFT",
                "clipDurSec": dur_s,
                "repsDetected": 0.0,
                "boundaryFlags": [],
                "warnings": [],
                "detector": detector,
                "reason": "Hold duration < 12s — likely setup or walk-by.",
            }

    s_sec = float(chosen["startSec"])
    e_sec = float(chosen["endSec"])
    lead_dead = round(max(0.0, s_sec), 2)
    tail_dead = round(max(0.0, dur_s - e_sec), 2)
    raw_reps = float(chosen.get("repCount") or 0.0)
    reps: int | float = int(round(raw_reps)) if abs(raw_reps - round(raw_reps)) < 1e-6 else round(raw_reps, 1)
    sug_start = round(s_sec, 2)
    sug_end = round(e_sec, 2)
    sug_dur = round(max(0.0, e_sec - s_sec), 2)

    started_mid_rep = bool(chosen.get("startedMidRep")) if chosen is situp_blk else False
    ended_mid_rep = bool(chosen.get("endedMidRep")) if chosen is situp_blk else False

    unilateral_mode: str | None = None
    reps_per_leg: int | float | None = None
    leg_reps: list[int] | None = None
    foot_switch_sec: float | None = None
    split_info = chosen.get("unilateralSplit")
    if not (isinstance(split_info, dict) and split_info.get("detected")):
        split_info = None
    if unilat and not is_hold:
        if split_info is not None:
            unilateral_mode = "both_legs"
            leg_reps = [int(split_info.get("side1Reps") or split_info["leg1Reps"]), int(split_info.get("side2Reps") or split_info["leg2Reps"])]
            reps_per_leg = split_info.get("perSideReps") if split_info.get("perSideReps") is not None else split_info["perLegReps"]
            foot_switch_sec = float(split_info["splitSec"])
        elif logged_reps is not None and float(logged_reps) > 0:
            lr = float(logged_reps)
            if abs(float(reps) - lr) <= max(2.0, 0.30 * lr):
                unilateral_mode = "single_leg"
                reps_per_leg = reps
            else:
                unilateral_mode = "both_legs"
                half_r = float(reps) * 0.5
                reps_per_leg = int(round(half_r)) if abs(half_r - round(half_r)) < 1e-6 else round(half_r, 1)
        else:
            if float(reps) >= 14.0:
                unilateral_mode = "both_legs"
                half_r = float(reps) * 0.5
                reps_per_leg = int(round(half_r)) if abs(half_r - round(half_r)) < 1e-6 else round(half_r, 1)
            else:
                unilateral_mode = "single_leg"
                reps_per_leg = reps

    blind_raw = chosen.get("blindRepCount") if chosen.get("blindRepCount") is not None else reps
    blind_reps_per_side: int | float | None = None
    if unilat and not is_hold and blind_raw is not None:
        if split_info is not None:
            per_s = split_info.get("perSideReps") if split_info.get("perSideReps") is not None else split_info.get("perLegReps")
            blind_reps_per_side = per_s if per_s is not None else blind_raw
        elif unilateral_mode == "both_legs":
            half_b = float(blind_raw) * 0.5
            blind_reps_per_side = int(round(half_b)) if abs(half_b - round(half_b)) < 1e-6 else round(half_b, 1)
        else:
            blind_reps_per_side = blind_raw
    blind_conf = chosen.get("blindConfidence") if chosen.get("blindConfidence") is not None else chosen.get("repConfidence")

    base_status = "OK"
    reason = "Clean lift window"
    if lead_dead >= 4.5 or tail_dead >= 3.5:
        base_status = "TRIM_LOOSE"
        reasons: list[str] = []
        if lead_dead >= 4.5:
            reasons.append(f"{lead_dead:.1f}s idle before lift")
        if tail_dead >= 3.5:
            reasons.append(f"{tail_dead:.1f}s idle after lift")
        reason = "Extra idle footage: " + " + ".join(reasons)

    final_status, boundary_flags, cut_msg = check_cut_short_and_boundaries(
        status=base_status,
        clip_dur_sec=dur_s,
        suggest_start_sec=sug_start,
        suggest_end_sec=sug_end,
        reps_detected=float(reps),
        logged_reps=logged_reps,
        is_unilateral=unilat,
        is_hold=is_hold,
        unilateral_mode=unilateral_mode,
        started_mid_rep=started_mid_rep,
        ended_mid_rep=ended_mid_rep,
        mid_rep_checked=(chosen is situp_blk),
    )
    warnings: list[str] = []
    if cut_msg:
        reason = cut_msg
        warnings.append(cut_msg)

    return {
        "status": final_status,
        "clipDurSec": dur_s,
        "suggestStartSec": sug_start,
        "suggestEndSec": sug_end,
        "suggestDurSec": sug_dur,
        "leadDeadSec": lead_dead,
        "tailDeadSec": tail_dead,
        "repsDetected": reps,
        "blindReps": blind_raw,
        "blindRepsPerSide": blind_reps_per_side,
        "repConfidence": chosen.get("repConfidence"),
        "blindConfidence": blind_conf,
        "detectorMethod": str(chosen.get("detectorMethod") or detector),
        "unilateralMode": unilateral_mode,
        "repsPerLeg": reps_per_leg,
        "legReps": leg_reps,
        "sideReps": leg_reps,
        "unilateralSplit": split_info,
        "footSwitchSec": foot_switch_sec,
        "startedMidRep": started_mid_rep,
        "endedMidRep": ended_mid_rep,
        "boundaryFlags": boundary_flags,
        "warnings": warnings,
        "detector": detector,
        "markerUsed": bool(bar_res.get("markerUsed")) if bar_res else False,
        "reason": reason,
    }


def _round_half_reps(val: float) -> int | float:
    r = round(float(val) * 2.0) / 2.0
    return int(round(r)) if abs(r - round(r)) < 1e-6 else round(r, 1)


def _clear_pose_vram_cache() -> None:
    """Release cached pose models and flush CUDA allocator between sequential passes."""
    ld.clear_pose_model_cache()
    bt.set_pose_veto_model_override(None)
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def merge_hybrid_audit_result(
    n_res: dict[str, Any],
    m_res: dict[str, Any],
    *,
    logged_reps: float | int | None = None,
    is_unilateral: bool = False,
    is_hold: bool = False,
    start_guard_sec: float = 4.0,
    start_min_delta_sec: float = 0.5,
    end_disagree_warn_sec: float = 4.0,
    hybrid_label: str = "yolo11n+yolo11m",
) -> dict[str, Any]:
    """Merge Pass-1 (yolo11n) and Pass-2 (yolo11m) audit results with start-chop guard."""
    n_miss = n_res.get("status") == "BOGUS_NON_LIFT" and str(n_res.get("detector") or "") == "none"
    m_miss = m_res.get("status") == "BOGUS_NON_LIFT" and str(m_res.get("detector") or "") == "none"

    if n_miss and not m_miss:
        out = dict(n_res)
        out.update(m_res)
        out["hybrid"] = {
            "mode": hybrid_label,
            "rescuedByM": True,
            "startApplied": True,
            "repsChanged": True,
            "guardBlocked": False,
            "nStatus": n_res.get("status"),
            "mReps": m_res.get("repsDetected"),
            "mStart": m_res.get("suggestStartSec"),
            "mEnd": m_res.get("suggestEndSec"),
        }
        return out

    if m_miss:
        out = dict(n_res)
        out["hybrid"] = {
            "mode": hybrid_label,
            "mMissed": True,
            "rescuedByM": False,
            "startApplied": False,
            "repsChanged": False,
            "guardBlocked": False,
        }
        return out

    out = dict(n_res)
    n_reps = n_res.get("repsDetected")
    m_reps = m_res.get("repsDetected")
    reps_changed = False
    if not is_hold and isinstance(n_reps, (int, float)) and isinstance(m_reps, (int, float)):
        blended = _round_half_reps((float(n_reps) + float(m_reps)) * 0.5)
        reps_changed = float(blended) != float(n_reps)
        out["repsDetected"] = blended
        if isinstance(n_res.get("blindReps"), (int, float)) and isinstance(m_res.get("blindReps"), (int, float)):
            out["blindReps"] = _round_half_reps(
                (float(n_res["blindReps"]) + float(m_res["blindReps"])) * 0.5
            )
        if is_unilateral:
            if out.get("unilateralMode") == "both_legs":
                out["repsPerLeg"] = _round_half_reps(float(blended) * 0.5)
                if isinstance(out.get("blindReps"), (int, float)):
                    out["blindRepsPerSide"] = _round_half_reps(float(out["blindReps"]) * 0.5)
            else:
                out["repsPerLeg"] = blended
                if isinstance(out.get("blindReps"), (int, float)):
                    out["blindRepsPerSide"] = out["blindReps"]

    dur_s = float(n_res.get("clipDurSec") or m_res.get("clipDurSec") or 0.0)
    n_s_raw = n_res.get("suggestStartSec")
    n_e_raw = n_res.get("suggestEndSec")
    m_s_raw = m_res.get("suggestStartSec")
    m_e_raw = m_res.get("suggestEndSec")
    warnings = list(n_res.get("warnings") or [])
    extra_notes: list[str] = []
    start_applied = False
    guard_blocked = False

    if (
        n_s_raw is not None
        and n_e_raw is not None
        and m_s_raw is not None
        and m_e_raw is not None
    ):
        n_start = float(n_s_raw)
        n_end = float(n_e_raw)
        m_start = float(m_s_raw)
        m_end = float(m_e_raw)
        start_delta = m_start - n_start
        if start_delta > start_guard_sec:
            final_start = n_start
            guard_blocked = True
            note = f"11m sanity guard blocked +{start_delta:.1f}s late start shift ({n_start:.1f}s -> {m_start:.1f}s)"
            warnings.append(note)
            extra_notes.append(note)
        elif abs(start_delta) >= start_min_delta_sec and m_start < n_end - 1.0:
            final_start = round(m_start, 2)
            start_applied = True
        else:
            final_start = n_start
        final_end = n_end
        if (n_end - m_end) > end_disagree_warn_sec:
            note = f"11m end sanity note: 11m ended {n_end - m_end:.1f}s earlier ({m_end:.1f}s vs {n_end:.1f}s)"
            warnings.append(note)
            extra_notes.append(note)

        lead_dead = round(max(0.0, final_start), 2)
        tail_dead = round(max(0.0, dur_s - final_end), 2)
        out["suggestStartSec"] = round(final_start, 2)
        out["suggestEndSec"] = round(final_end, 2)
        out["suggestDurSec"] = round(max(0.0, final_end - final_start), 2)
        out["leadDeadSec"] = lead_dead
        out["tailDeadSec"] = tail_dead

        base_status = "OK"
        reason = "Clean lift window"
        if lead_dead >= 4.5 or tail_dead >= 3.5:
            base_status = "TRIM_LOOSE"
            bits: list[str] = []
            if lead_dead >= 4.5:
                bits.append(f"{lead_dead:.1f}s idle before lift")
            if tail_dead >= 3.5:
                bits.append(f"{tail_dead:.1f}s idle after lift")
            reason = "Extra idle footage: " + " + ".join(bits)

        mid_chk = str(n_res.get("detector") or "") == "pose_situp:sh_y"
        final_status, b_flags, cut_msg = check_cut_short_and_boundaries(
            status=base_status,
            clip_dur_sec=dur_s,
            suggest_start_sec=out["suggestStartSec"],
            suggest_end_sec=out["suggestEndSec"],
            reps_detected=float(out.get("repsDetected") or 0.0),
            logged_reps=logged_reps,
            is_unilateral=is_unilateral,
            is_hold=is_hold,
            unilateral_mode=out.get("unilateralMode"),
            started_mid_rep=bool(out.get("startedMidRep")),
            ended_mid_rep=bool(out.get("endedMidRep")),
            mid_rep_checked=mid_chk,
        )
        if cut_msg:
            reason = cut_msg
            if cut_msg not in warnings:
                warnings.append(cut_msg)
        elif extra_notes and final_status == "OK":
            reason = f"Clean lift window ({extra_notes[-1]})"
        out["status"] = final_status
        out["boundaryFlags"] = b_flags
        out["reason"] = reason
        out["warnings"] = warnings

    out["hybrid"] = {
        "mode": hybrid_label,
        "rescuedByM": False,
        "nReps": n_reps,
        "mReps": m_reps,
        "nStart": n_s_raw,
        "mStart": m_s_raw,
        "mEnd": m_e_raw,
        "startApplied": start_applied,
        "repsChanged": reps_changed,
        "guardBlocked": guard_blocked,
    }
    return out


def _human_ex_name(ex_id: str, file_name: str = "", custom_names: dict[str, str] | None = None) -> str:
    if custom_names and ex_id in custom_names and custom_names[ex_id].strip():
        return custom_names[ex_id].strip()
    if file_name:
        stem = Path(file_name).stem
        parts = stem.split("_")
        if len(parts) >= 3 and parts[-2].isdigit() and len(parts[-2]) == 6:
            return " ".join(parts[:-2]).replace("-", " ")
    return ex_id.replace("-", " ").title()


def _create_offline_cam_service(root: Path) -> Any | None:
    """Instantiate ArmoryCamService strictly offline (no RTSP threads) for tape cutting."""
    try:
        from armory_cam_server import ArmoryCamService  # type: ignore

        return ArmoryCamService(
            root_dir=root,
            voice_autostart=False,
            share_publish_enabled=False,
        )
    except Exception:
        return None


def _default_cams_and_policy_for_ex(
    ex_id: str,
    ex_name: str,
    backup_exercises: dict[str, dict[str, Any]] | None = None,
) -> tuple[list[str], dict[str, Any]]:
    ex_low = f"{ex_id} {ex_name}".lower()
    cams: list[str] = []
    if backup_exercises and ex_id in backup_exercises:
        raw_cams = backup_exercises[ex_id].get("cams")
        if isinstance(raw_cams, list):
            cams = [str(c).strip() for c in raw_cams if str(c).strip() and str(c).strip().lower() != "smith wide"]
    if not cams:
        cams = [_default_camera_for_ex(ex_id, ex_name)]

    if any(k in ex_low for k in ("isometric", "hold", "dead-hang", "plank")):
        policy = {"primary": "timer_window", "fallback": "motion", "audit": True}
    elif any(k in ex_low for k in ("pull-up", "pull up", "chin-up", "chin up", "dip", "hanging-leg", "chest-fly", "pec-deck")):
        policy = {"primary": "pose_v2", "fallback": "motion", "audit": True}
    elif any(k in ex_low for k in ("cable", "pulldown", "pushdown", "face-pull", "crunch")):
        policy = {"primary": "marker_cable", "fallback": "pose_v2", "audit": True}
    elif any(k in ex_low for k in ("dumbbell", "lateral", "curl", "rear-delt", "rear delt")):
        policy = {"primary": "pose_db", "fallback": "motion", "audit": True}
    else:
        policy = {"primary": "marker_bar", "fallback": "pose_v2", "audit": True}
    return cams, policy


def _stage_or_apply_backfill_for_set(
    svc: Any,
    *,
    root: Path,
    target_date: str,
    session_id: str,
    ex_id: str,
    ex_name: str,
    set_id: str,
    set_tag: str,
    set_at_ms: int,
    prev_set_at_ms: int | None,
    logged_reps: float | int | None,
    is_unilateral: bool,
    backup_exercises: dict[str, dict[str, Any]],
    pose_profiles: dict[str, Any],
    trust_state: dict[str, Any],
    claimed_spans: list[tuple[int, int]] | None = None,
) -> dict[str, Any] | None:
    if svc is None or not session_id or not set_at_ms:
        return None
    cams, policy = _default_cams_and_policy_for_ex(ex_id, ex_name, backup_exercises)
    cam_cfg = None
    for cname in cams + ["Rack Cam", "Smith Cam"]:
        cam_cfg = svc._find_camera_exact(cname) or svc._find_camera(cname)
        if cam_cfg is not None:
            break
    if cam_cfg is None:
        return None

    hard_floor_ms = max(0, int(set_at_ms) - 180_000, (int(prev_set_at_ms) + 2_000) if prev_set_at_ms else 0)
    win_e = int(set_at_ms) + 3_000
    win_s = max(hard_floor_ms, int(set_at_ms) - 105_000)
    if win_e - win_s < 4_000:
        return None

    methods = [str(policy.get("primary") or "pose_v2")]
    fb = str(policy.get("fallback") or "motion")
    if fb and fb != "none" and fb not in methods:
        methods.append(fb)
    if "motion" not in methods:
        methods.append("motion")

    cv_methods = [m for m in methods if m not in ("none", "timer_window", "motion")]
    scan_path: Path | None = None
    bounds: tuple[int, int] | None = None
    method_used = ""
    try:
        if cv_methods:
            scan_fps = 5.0 if all(m in ("pose_v2", "pose_db") for m in cv_methods) else 24.0
            cand_scan = root / "previews" / f".bf_scan_{_safe_slug(set_id)[:14]}.mp4"
            cand_scan.parent.mkdir(parents=True, exist_ok=True)
            if svc._encode_smart_scan_clip(cam_cfg, session_id, win_s, win_e, cand_scan, scan_fps=scan_fps):
                scan_path = cand_scan
            else:
                cand_scan.unlink(missing_ok=True)

        for meth in methods:
            if meth in cv_methods and scan_path is None:
                continue
            det_kw: dict[str, Any] = {
                "session_id": session_id,
                "cam_cfg": cam_cfg,
                "win_s": win_s,
                "win_e": win_e,
                "set_at_ms": int(set_at_ms),
                "equip": None,
                "ex_name": ex_name,
                "ex_id": ex_id,
                "logged_reps": float(logged_reps) if (logged_reps is not None and float(logged_reps) >= 2.0) else None,
                "shared_scan_path": scan_path,
            }
            cand_b = svc._detect_window_for_method(meth, **det_kw)
            if cand_b is not None and cand_b[1] > hard_floor_ms + 4_000:
                bounds = cand_b
                method_used = meth
                break
    finally:
        if scan_path is not None:
            scan_path.unlink(missing_ok=True)

    wide_gap_fallback = False
    if bounds is None and claimed_spans is not None:
        try:
            max_start_ms = int(set_at_ms) + 15_000
            wide_cands = ll.detect_unclaimed_lifts_on_tape(
                svc,
                session_id,
                cam_cfg.name,
                claimed_spans=claimed_spans,
                ex_id=ex_id,
                ex_name=ex_name,
                target_reps=float(logged_reps) if (logged_reps is not None and float(logged_reps) >= 2.0) else None,
                around_ms=int(set_at_ms),
                max_start_ms=max_start_ms,
                attach_thumbs=False,
            )
            matching_cands = [
                c for c in wide_cands
                if int(c["startMs"]) <= max_start_ms and ll._reps_agree(c.get("repCount"), logged_reps)
            ]
            if matching_cands:
                matching_cands.sort(key=lambda c: (int(c.get("matchScore") or 0), -abs(int(c["endMs"]) - int(set_at_ms))), reverse=True)
                best_wc = matching_cands[0]
                bounds = (int(best_wc["startMs"]), int(best_wc["endMs"]))
                method_used = "unclaimed_gap_pose"
                wide_gap_fallback = True
        except Exception:
            pass

    if bounds is None:
        return None

    b_s, b_e = int(bounds[0]), int(bounds[1])
    segs = svc.find_segments(cam_cfg.name, session_id, b_s, b_e, source_filter="all")
    if not segs:
        return None

    cand_dir = root / "audits" / "backfill_candidates" / target_date
    cand_dir.mkdir(parents=True, exist_ok=True)
    cand_name = f"{_safe_slug(ex_name)}_{_safe_slug(set_tag)}_{_safe_slug(set_id)}.mp4"
    cand_path = cand_dir / cand_name
    ok_enc = svc._encode_segments_mp4(
        segs,
        cam_cfg,
        b_s,
        b_e,
        cand_path,
        include_audio=True,
        fast_defish=True,
    )
    if not ok_enc or not cand_path.is_file() or cand_path.stat().st_size <= 1000:
        return None

    cal_prof = pc.lookup_pose_profile(
        pose_profiles,
        ex_id=ex_id,
        ex_name=ex_name,
        camera=cam_cfg.name,
    )
    audit_res = audit_single_clip(
        cand_path,
        ex_id=ex_id,
        camera=cam_cfg.name,
        ex_name=ex_name,
        logged_reps=logged_reps,
        is_unilateral=is_unilateral,
        use_logged_reps_prior=True,
        cal_profile=cal_prof,
    )

    can_auto = (
        not wide_gap_fallback
        and trust_state.get("mode") == "auto"
        and int(trust_state.get("cleanStreak") or 0) >= int(trust_state.get("autoThreshold") or 10)
        and audit_res.get("status") == "OK"
    )
    if can_auto:
        clips = svc.cut_clips_multi(
            session_id=session_id,
            ex_name=ex_name,
            start_ms=b_s,
            end_ms=b_e,
            cameras=cams,
            include_audio=True,
            extra_meta={"autoClip": True, "autoBackfill": True, "setId": set_id, "exId": ex_id},
        )
        if clips:
            bf_id = f"bf_{target_date}_{set_id}"
            att_entries = bm.build_attach_entries(
                clips,
                clips_root=Path(svc.clips_root),
                session_id=session_id,
                ex_id=ex_id,
                set_id=set_id,
                source="auto_backfill",
                backfill_id=bf_id,
            )
            bm.enqueue_phone_attachments(root, att_entries)
            cand_path.unlink(missing_ok=True)
            prim = clips[0]
            rel_lan = str(prim.get("lanUrl") or f"/clips/{target_date}/{prim['fileName']}")
            prim_path = Path(svc.clips_root) / target_date / prim["fileName"]
            return {
                "state": "auto_applied",
                "clipPath": prim_path if prim_path.is_file() else cand_path,
                "clipSource": "backfill_auto",
                "camera": prim.get("camera") or cam_cfg.name,
                "allCameras": [a["camera"] for a in att_entries],
                "fileName": prim["fileName"],
                "lanUrl": rel_lan,
                "clipStartMs": b_s,
                "clipEndMs": b_e,
                "method": method_used,
                "cameras": cams,
                "auditRes": audit_res,
                "appliedClips": [
                    {
                        "id": a["id"],
                        "camera": a["camera"],
                        "fileName": a["fileName"],
                        "lanUrl": a["lanUrl"],
                        "durationSec": a["durationSec"],
                    }
                    for a in att_entries
                ],
            }

    rel_cand = f"{target_date}/{cand_name}"
    return {
        "state": "staged",
        "clipPath": cand_path,
        "clipSource": "backfill_staged",
        "camera": cam_cfg.name,
        "allCameras": cams,
        "fileName": cand_name,
        "lanUrl": f"/api/clips/audits/backfill-clip/{rel_cand}",
        "candidateRelPath": rel_cand,
        "clipStartMs": b_s,
        "clipEndMs": b_e,
        "method": method_used,
        "cameras": cams,
        "auditRes": audit_res,
        "appliedClips": [],
    }


def _generate_tape_review_clip(
    svc: Any,
    *,
    root: Path,
    target_date: str,
    session_id: str,
    ex_id: str,
    ex_name: str,
    set_tag: str,
    set_at_ms: int,
) -> tuple[Path, str, int, int] | None:
    if svc is None or not session_id or not set_at_ms:
        return None
    cam_name = _default_camera_for_ex(ex_id, ex_name)
    cam_cfg = svc._find_camera_exact(cam_name) or svc._find_camera(cam_name)
    if cam_cfg is None:
        return None
    win_s = max(0, int(set_at_ms) - 75_000)
    win_e = int(set_at_ms) + 5_000
    segs = svc.find_segments(cam_cfg.name, session_id, win_s, win_e, source_filter="all")
    if not any(s.end_ms > win_s and s.start_ms < win_e for s in segs):
        # Try Rack Cam / Smith Cam fallback if default camera wasn't recording
        for fb in ("Rack Cam", "Smith Cam"):
            if fb == cam_cfg.name:
                continue
            fb_cfg = svc._find_camera_exact(fb)
            if fb_cfg is not None:
                fb_segs = svc.find_segments(fb_cfg.name, session_id, win_s, win_e, source_filter="all")
                if any(s.end_ms > win_s and s.start_ms < win_e for s in fb_segs):
                    cam_cfg = fb_cfg
                    segs = fb_segs
                    break
        else:
            return None

    out_dir = root / "audits" / "review_clips" / target_date
    out_dir.mkdir(parents=True, exist_ok=True)
    fname = f"{_safe_slug(ex_name)}_{_safe_slug(set_tag)}.mp4"
    out_path = out_dir / fname
    if not (out_path.is_file() and out_path.stat().st_size > 1000):
        ok = svc._encode_segments_mp4(segs, cam_cfg, win_s, win_e, out_path, fast_defish=True)
        if not ok or not out_path.is_file():
            return None
    return out_path, cam_cfg.name, win_s, win_e


def _render_set_visuals(
    cp0: Path,
    proofs_dir: Path,
    *,
    target_date: str,
    ex_name: str,
    set_lbl: str,
    res: dict[str, Any],
) -> tuple[str, str]:
    status = str(res.get("status") or "OK")
    sug_rng: tuple[float, float] | None = None
    if res.get("suggestStartSec") is not None and res.get("suggestEndSec") is not None:
        sug_rng = (float(res["suggestStartSec"]), float(res["suggestEndSec"]))
    proof_name = f"{target_date}_{cp0.stem}.jpg"
    poster_name = f"{target_date}_{cp0.stem}_poster.jpg"
    title_line = f"{ex_name} {set_lbl} | {status}"
    if sug_rng is not None:
        title_line += f" | {sug_rng[0]:.1f}..{sug_rng[1]:.1f}s ({float(res.get('repsDetected') or 0):g}r)"
    _render_proof_strip(cp0, proofs_dir / proof_name, status, title_line, suggest_range=sug_rng)
    _render_poster_frame(cp0, proofs_dir / poster_name, suggest_range=sug_rng)
    return proof_name, poster_name


def _recompute_scorecard_counts(
    audited_sets: list[dict[str, Any]],
    counts: dict[str, int],
) -> float:
    counts["ok"] = 0
    counts["trimLoose"] = 0
    counts["cutShort"] = 0
    counts["bogus"] = 0
    counts["missing"] = 0
    total_dead = 0.0
    for row in audited_sets:
        st = str(row.get("status") or "")
        if st == "OK":
            counts["ok"] += 1
        elif st == "TRIM_LOOSE":
            counts["trimLoose"] += 1
            total_dead += float(row.get("leadDeadSec") or 0.0) + float(row.get("tailDeadSec") or 0.0)
        elif st == "CUT_SHORT":
            counts["cutShort"] += 1
        elif st == "MISSING_CLIP":
            counts["missing"] += 1
        else:
            counts["bogus"] += 1
    return total_dead


def _run_hybrid_pass2(
    *,
    m_path: Path,
    target_date: str,
    root: Path,
    proofs_dir: Path,
    audited_sets: list[dict[str, Any]],
    saved_candidates: list[dict[str, Any]],
    missing_candidates: list[dict[str, Any]],
    counts: dict[str, int],
) -> dict[str, Any]:
    """Run sequential Pass-2 model (`yolo11m-pose.pt`) after Pass-1 VRAM is released."""
    summary: dict[str, Any] = {
        "enabled": True,
        "model": m_path.name,
        "clipsChecked": 0,
        "startAdjusted": 0,
        "repsAdjusted": 0,
        "rescuedByM": 0,
        "guardBlocked": 0,
    }
    _clear_pose_vram_cache()
    try:
        ld.set_default_pose_model(m_path)
        bt.set_pose_veto_model_override(m_path)
        hybrid_label = f"yolo11n+{m_path.stem.replace('-pose', '')}"

        for item in saved_candidates:
            idx = int(item["rowIdx"])
            row = audited_sets[idx]
            try:
                m_res = audit_single_clip(
                    item["cp0"],
                    ex_id=item["exId"],
                    camera=item["camera"],
                    ex_name=item["exName"],
                    logged_reps=item["loggedReps"],
                    is_unilateral=item["isUnilateral"],
                    use_logged_reps_prior=True,
                    cal_profile=item["calProf"],
                )
            except Exception:
                continue
            summary["clipsChecked"] += 1
            merged = merge_hybrid_audit_result(
                row,
                m_res,
                logged_reps=item["loggedReps"],
                is_unilateral=item["isUnilateral"],
                is_hold=(item["exId"] in _TIME_HOLD_IDS),
                hybrid_label=hybrid_label,
            )
            h_meta = merged.get("hybrid") or {}
            if h_meta.get("startApplied"):
                summary["startAdjusted"] += 1
            if h_meta.get("repsChanged"):
                summary["repsAdjusted"] += 1
            if h_meta.get("rescuedByM"):
                summary["rescuedByM"] += 1
            if h_meta.get("guardBlocked"):
                summary["guardBlocked"] += 1

            if h_meta.get("startApplied") or h_meta.get("repsChanged") or h_meta.get("rescuedByM"):
                _render_set_visuals(
                    item["cp0"],
                    proofs_dir,
                    target_date=target_date,
                    ex_name=item["exName"],
                    set_lbl=item["setLabel"],
                    res=merged,
                )
            audited_sets[idx] = merged

        for miss in missing_candidates:
            idx = int(miss["rowIdx"])
            try:
                bf_res = _stage_or_apply_backfill_for_set(
                    miss["offlineSvc"],
                    root=root,
                    target_date=target_date,
                    session_id=miss["sessId"],
                    ex_id=miss["exId"],
                    ex_name=miss["exName"],
                    set_id=miss["setId"],
                    set_tag=miss["setTag"],
                    set_at_ms=miss["setAtMs"],
                    prev_set_at_ms=miss["prevSetAtMs"],
                    logged_reps=miss["loggedReps"],
                    is_unilateral=miss["isUnilateral"],
                    backup_exercises=miss["backupExercises"],
                    pose_profiles=miss["poseProfiles"],
                    trust_state=miss["trustState"],
                )
            except Exception:
                bf_res = None
            if bf_res is None:
                continue
            ar = dict(bf_res["auditRes"])
            if ar.get("status") == "BOGUS_NON_LIFT" and str(ar.get("detector") or "") == "none":
                continue
            if bf_res["state"] == "auto_applied":
                counts["backfillAutoApplied"] += 1
            else:
                counts["backfillStaged"] += 1
            proof_name, poster_name = _render_set_visuals(
                bf_res["clipPath"],
                proofs_dir,
                target_date=target_date,
                ex_name=miss["exName"],
                set_lbl=miss["setLabel"],
                res=ar,
            )
            ar["hybrid"] = {
                "mode": hybrid_label,
                "rescuedByM": True,
                "startApplied": True,
                "repsChanged": True,
                "guardBlocked": False,
                "nStatus": "MISSING_CLIP",
            }
            summary["rescuedByM"] += 1
            base_row = audited_sets[idx]
            audited_sets[idx] = {
                **base_row,
                "clipSource": str(bf_res["clipSource"]),
                "camera": str(bf_res["camera"]),
                "allCameras": list(bf_res["allCameras"]),
                "fileName": bf_res["clipPath"].name,
                "lanUrl": str(bf_res["lanUrl"]),
                "backfill": {
                    "state": bf_res["state"],
                    "method": bf_res["method"],
                    "cameras": bf_res["cameras"],
                    "autoStartMs": int(bf_res["clipStartMs"]),
                    "autoEndMs": int(bf_res["clipEndMs"]),
                    "candidateRelPath": bf_res.get("candidateRelPath", ""),
                    "appliedClips": bf_res.get("appliedClips", []),
                },
                "autoClip": False,
                "clipStartMs": int(bf_res["clipStartMs"]),
                "clipEndMs": int(bf_res["clipEndMs"]),
                "proofImage": proof_name,
                "posterImage": poster_name,
                **ar,
            }
    finally:
        ld.set_default_pose_model(None)
        _clear_pose_vram_cache()
    return summary


def run_clip_audit(
    target_date: str,
    *,
    root: Path = DEFAULT_ROOT,
    backup_dir: Path = DEFAULT_BACKUP_DIR,
    generate_missing: bool = False,
    stage_backfills: bool = False,
    rebuild_profiles: bool = True,
    hybrid_model: str | Path | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    audits_dir = root / "audits"
    clips_root = root / "clips"
    proofs_dir = audits_dir / "clip_proofs"
    tapes_root = root / "tapes"
    audits_dir.mkdir(parents=True, exist_ok=True)
    proofs_dir.mkdir(parents=True, exist_ok=True)

    backup = _load_backup_doc(backup_dir, target_date)
    if backup is None:
        return {
            "ok": True,
            "skipped": True,
            "reason": "no_backup_file",
            "date": target_date,
        }

    day_sessions = [
        s for s in (backup.get("sessions") or [])
        if isinstance(s, dict)
        and s.get("startMs")
        and _local_day(s["startMs"]) == target_date
        and any(st.get("done") for ex in (s.get("exs") or []) for st in (ex.get("sets") or []))
    ]
    if not day_sessions:
        return {
            "ok": True,
            "skipped": True,
            "reason": "rest_or_no_strength_session",
            "date": target_date,
        }

    videos_by_id = {str(v["id"]): v for v in (backup.get("videos") or []) if isinstance(v, dict) and v.get("id")}
    backup_exercises = {
        str(e["id"]): e
        for e in (backup.get("exercises") or [])
        if isinstance(e, dict) and e.get("id")
    }
    custom_ex_names = {
        eid: str(e["name"])
        for eid, e in backup_exercises.items()
        if e.get("name")
    }
    clip_idx = _load_clip_index(clips_root)
    pose_profiles = pc.load_pose_profiles(root)
    missed_events = _load_missed_autoclips(audits_dir, target_date)
    offline_svc: Any | None = _create_offline_cam_service(root) if (generate_missing or stage_backfills) else None
    resolved_bf_keys = bm.load_resolved_backfill_keys(root) if stage_backfills else set()
    trust_state = bm.load_trust_state(root) if stage_backfills else bm._default_trust_state()

    audited_sets: list[dict[str, Any]] = []
    hybrid_saved_candidates: list[dict[str, Any]] = []
    hybrid_missing_candidates: list[dict[str, Any]] = []
    counts = {
        "totalSets": 0,
        "ok": 0,
        "trimLoose": 0,
        "cutShort": 0,
        "overlap": 0,
        "bogus": 0,
        "missing": 0,
        "backfillStaged": 0,
        "backfillAutoApplied": 0,
    }
    total_dead_saved = 0.0

    for sess in sorted(day_sessions, key=lambda x: x.get("startMs", 0)):
        sess_name = str(sess.get("name") or "Strength")
        sess_id = str(sess.get("id") or "")
        has_tape = bool(sess_id and (tapes_root / sess_id).is_dir())
        done_times = sorted(
            int(st_row["at"])
            for ex_row in (sess.get("exs") or [])
            for st_row in (ex_row.get("sets") or [])
            if st_row.get("done") and isinstance(st_row.get("at"), (int, float))
        )
        sess_claimed_spans_by_cam: dict[str, list[tuple[int, int]]] = {}
        for ex_row in (sess.get("exs") or []):
            for st_row in (ex_row.get("sets") or []):
                for vid in (st_row.get("vids") or []):
                    vm_c = videos_by_id.get(str(vid))
                    if not isinstance(vm_c, dict):
                        continue
                    c_cam = str(vm_c.get("camera") or "").strip().lower()
                    cs_ms = vm_c.get("clipStartMs")
                    ce_ms = vm_c.get("clipEndMs")
                    if c_cam and isinstance(cs_ms, (int, float)) and isinstance(ce_ms, (int, float)) and ce_ms > cs_ms:
                        sess_claimed_spans_by_cam.setdefault(c_cam, []).append((int(cs_ms), int(ce_ms)))
        for ex_i, se in enumerate(sess.get("exs") or []):
            ex_id = str(se.get("exId") or "")
            work_n = 0
            prev_same_ex_at_ms: int | None = None
            for st_idx, st in enumerate(se.get("sets") or []):
                is_w = st.get("kind") == "w"
                if not is_w:
                    work_n += 1
                if not st.get("done"):
                    continue
                set_lbl = "Warm-up" if is_w else f"Set {work_n}"
                set_tag = f"w{st_idx + 1}" if is_w else f"s{work_n}"
                set_id = str(st.get("id") or (f"w{st_idx + 1}" if is_w else work_n))
                set_key = f"{sess_id}:{ex_id}:{set_id}"

                raw_r = st.get("r")
                logged_reps: float | int | None = None
                if isinstance(raw_r, (int, float)):
                    logged_reps = int(raw_r) if float(raw_r).is_integer() else round(float(raw_r), 1)
                raw_w = st.get("w")
                logged_w_kg = round(float(raw_w), 2) if isinstance(raw_w, (int, float)) else None
                logged_w_lb = round(float(raw_w) * _KG_TO_LB, 1) if isinstance(raw_w, (int, float)) else None
                set_at_ms = int(st["at"]) if isinstance(st.get("at"), (int, float)) else None
                prev_any_at_ms: int | None = None
                if set_at_ms is not None:
                    earlier = [t for t in done_times if t < set_at_ms]
                    prev_any_at_ms = earlier[-1] if earlier else None
                is_batch_checkoff = bool(
                    set_at_ms is not None
                    and prev_same_ex_at_ms is not None
                    and 0 <= (set_at_ms - prev_same_ex_at_ms) < 15_000
                )
                if set_at_ms is not None:
                    prev_same_ex_at_ms = set_at_ms

                counts["totalSets"] += 1
                vids = [videos_by_id[str(vid)] for vid in (st.get("vids") or []) if str(vid) in videos_by_id]
                resolved_files: list[tuple[dict[str, Any], Path]] = []
                for vm in vids:
                    cp = _resolve_clip_path(clips_root, vm, target_date)
                    if cp is not None:
                        resolved_files.append((vm, cp))

                ex_name = _human_ex_name(
                    ex_id,
                    resolved_files[0][1].name if resolved_files else "",
                    custom_ex_names,
                )
                is_unilateral = _is_unilateral_ex(ex_id, ex_name)

                clip_source = "saved"
                vm0: dict[str, Any] = {}
                cp0: Path | None = None
                lan_url = ""
                cam0 = ""
                all_cams: list[str] = []
                clip_start_ms: int | None = None
                clip_end_ms: int | None = None
                backfill_meta: dict[str, Any] | None = None
                precomputed_res: dict[str, Any] | None = None

                if resolved_files:
                    vm0, cp0 = resolved_files[0]
                    cam0 = str(vm0.get("camera") or "")
                    all_cams = [str(vm.get("camera") or "") for vm, _ in resolved_files]
                    lan_url = _normalize_clip_url(
                        str(vm0.get("lanUrl") or ""),
                        f"/clips/{target_date}/{cp0.name}",
                    )
                    clip_start_ms = int(vm0["clipStartMs"]) if isinstance(vm0.get("clipStartMs"), (int, float)) else None
                    clip_end_ms = int(vm0["clipEndMs"]) if isinstance(vm0.get("clipEndMs"), (int, float)) else None
                elif (
                    stage_backfills
                    and has_tape
                    and set_at_ms
                    and offline_svc is not None
                    and not is_batch_checkoff
                    and (sess_id, set_id) not in resolved_bf_keys
                ):
                    cams_for_ex, _ = _default_cams_and_policy_for_ex(ex_id, ex_name, backup_exercises)
                    prim_cam_key = (cams_for_ex[0] if cams_for_ex else "Rack Cam").strip().lower()
                    bf_res = _stage_or_apply_backfill_for_set(
                        offline_svc,
                        root=root,
                        target_date=target_date,
                        session_id=sess_id,
                        ex_id=ex_id,
                        ex_name=ex_name,
                        set_id=set_id,
                        set_tag=set_tag,
                        set_at_ms=set_at_ms,
                        prev_set_at_ms=prev_any_at_ms,
                        logged_reps=logged_reps,
                        is_unilateral=is_unilateral,
                        backup_exercises=backup_exercises,
                        pose_profiles=pose_profiles,
                        trust_state=trust_state,
                        claimed_spans=sess_claimed_spans_by_cam.get(prim_cam_key, []),
                    )
                    if bf_res is not None:
                        cp0 = bf_res["clipPath"]
                        cam0 = str(bf_res["camera"])
                        all_cams = list(bf_res["allCameras"])
                        clip_source = str(bf_res["clipSource"])
                        lan_url = str(bf_res["lanUrl"])
                        clip_start_ms = int(bf_res["clipStartMs"])
                        clip_end_ms = int(bf_res["clipEndMs"])
                        precomputed_res = bf_res["auditRes"]
                        backfill_meta = {
                            "state": bf_res["state"],
                            "method": bf_res["method"],
                            "cameras": bf_res["cameras"],
                            "autoStartMs": clip_start_ms,
                            "autoEndMs": clip_end_ms,
                            "candidateRelPath": bf_res.get("candidateRelPath", ""),
                            "appliedClips": bf_res.get("appliedClips", []),
                        }
                        if bf_res["state"] == "auto_applied":
                            counts["backfillAutoApplied"] += 1
                        else:
                            counts["backfillStaged"] += 1
                elif generate_missing and has_tape and set_at_ms and offline_svc is not None:
                    gen = _generate_tape_review_clip(
                        offline_svc,
                        root=root,
                        target_date=target_date,
                        session_id=sess_id,
                        ex_id=ex_id,
                        ex_name=ex_name,
                        set_tag=set_tag,
                        set_at_ms=set_at_ms,
                    )
                    if gen is not None:
                        cp0, cam0, clip_start_ms, clip_end_ms = gen
                        all_cams = [cam0]
                        clip_source = "tape_generated"
                        lan_url = f"/api/clips/audits/review-clip/{target_date}/{cp0.name}"

                if cp0 is None:
                    counts["missing"] += 1
                    miss_row_idx = len(audited_sets)
                    audited_sets.append({
                        "sessionId": sess_id,
                        "sessionName": sess_name,
                        "exOrder": ex_i + 1,
                        "exId": ex_id,
                        "exName": ex_name,
                        "setId": set_id,
                        "setKey": set_key,
                        "setLabel": set_lbl,
                        "status": "MISSING_CLIP",
                        "clipSource": "missing",
                        "camera": "",
                        "fileName": "",
                        "lanUrl": "",
                        "loggedReps": logged_reps,
                        "loggedWeightKg": logged_w_kg,
                        "loggedWeightLb": logged_w_lb,
                        "setAtMs": set_at_ms,
                        "clipStartMs": None,
                        "clipEndMs": None,
                        "hasTape": has_tape,
                        "isUnilateral": is_unilateral,
                        "clipDurSec": 0.0,
                        "boundaryFlags": [],
                        "warnings": [],
                        "reason": "Completed set has no clip linked/on disk.",
                    })
                    if (
                        hybrid_model
                        and stage_backfills
                        and has_tape
                        and set_at_ms
                        and offline_svc is not None
                        and not is_batch_checkoff
                        and (sess_id, set_id) not in resolved_bf_keys
                    ):
                        hybrid_missing_candidates.append({
                            "rowIdx": miss_row_idx,
                            "offlineSvc": offline_svc,
                            "sessId": sess_id,
                            "exId": ex_id,
                            "exName": ex_name,
                            "setId": set_id,
                            "setTag": set_tag,
                            "setLabel": set_lbl,
                            "setAtMs": set_at_ms,
                            "prevSetAtMs": prev_any_at_ms,
                            "loggedReps": logged_reps,
                            "isUnilateral": is_unilateral,
                            "backupExercises": backup_exercises,
                            "poseProfiles": pose_profiles,
                            "trustState": trust_state,
                        })
                    continue

                idx_row = clip_idx.get(cp0.name, {})
                cal_prof = pc.lookup_pose_profile(
                    pose_profiles,
                    ex_id=ex_id,
                    ex_name=ex_name,
                    camera=cam0,
                )
                res = precomputed_res or audit_single_clip(
                    cp0,
                    ex_id=ex_id,
                    camera=cam0,
                    ex_name=ex_name,
                    logged_reps=logged_reps,
                    is_unilateral=is_unilateral,
                    use_logged_reps_prior=True,
                    cal_profile=cal_prof,
                )
                status = res["status"]
                if status == "OK":
                    counts["ok"] += 1
                elif status == "TRIM_LOOSE":
                    counts["trimLoose"] += 1
                    total_dead_saved += float(res.get("leadDeadSec") or 0.0) + float(res.get("tailDeadSec") or 0.0)
                elif status == "CUT_SHORT":
                    counts["cutShort"] += 1
                else:
                    counts["bogus"] += 1

                proof_name, poster_name = _render_set_visuals(
                    cp0,
                    proofs_dir,
                    target_date=target_date,
                    ex_name=ex_name,
                    set_lbl=set_lbl,
                    res=res,
                )

                saved_row_idx = len(audited_sets)
                audited_sets.append({
                    "sessionId": sess_id,
                    "sessionName": sess_name,
                    "exOrder": ex_i + 1,
                    "exId": ex_id,
                    "exName": ex_name,
                    "setId": set_id,
                    "setKey": set_key,
                    "setLabel": set_lbl,
                    "status": status,
                    "clipSource": clip_source,
                    "camera": cam0,
                    "allCameras": all_cams or ([cam0] if cam0 else []),
                    "fileName": cp0.name,
                    "lanUrl": lan_url,
                    **({"backfill": backfill_meta} if backfill_meta is not None else {}),
                    "autoClip": bool(idx_row.get("autoClip", clip_source == "saved")),
                    "loggedReps": logged_reps,
                    "loggedWeightKg": logged_w_kg,
                    "loggedWeightLb": logged_w_lb,
                    "setAtMs": set_at_ms,
                    "clipStartMs": clip_start_ms,
                    "clipEndMs": clip_end_ms,
                    "hasTape": has_tape,
                    "isUnilateral": is_unilateral,
                    "proofImage": proof_name,
                    "posterImage": poster_name,
                    **res,
                })
                if hybrid_model and float(res.get("clipDurSec") or 0.0) >= 2.0 and cp0.is_file():
                    hybrid_saved_candidates.append({
                        "rowIdx": saved_row_idx,
                        "cp0": cp0,
                        "exId": ex_id,
                        "camera": cam0,
                        "exName": ex_name,
                        "setLabel": set_lbl,
                        "loggedReps": logged_reps,
                        "isUnilateral": is_unilateral,
                        "calProf": cal_prof,
                    })

    hybrid_summary: dict[str, Any] = {"enabled": False}
    if hybrid_model and (hybrid_saved_candidates or hybrid_missing_candidates):
        m_path = ld.resolve_pose_model_path(hybrid_model)
        if m_path.is_file():
            hybrid_summary = _run_hybrid_pass2(
                m_path=m_path,
                target_date=target_date,
                root=root,
                proofs_dir=proofs_dir,
                audited_sets=audited_sets,
                saved_candidates=hybrid_saved_candidates,
                missing_candidates=hybrid_missing_candidates,
                counts=counts,
            )
            total_dead_saved = _recompute_scorecard_counts(audited_sets, counts)
        else:
            print(f"[ClipAudit] Hybrid model weights not found, keeping Pass-1 only: {m_path}", file=sys.stderr)
            hybrid_summary = {"enabled": False, "model": m_path.name, "skippedReason": "weights_missing"}

    overlap_promotions = apply_overlap_checks(audited_sets)
    if overlap_promotions:
        counts["overlap"] += overlap_promotions
        counts["ok"] = max(0, counts["ok"] - overlap_promotions)

    tot = max(1, counts["totalSets"])
    clean_pct = round(100.0 * counts["ok"] / tot, 1)
    needs_review = (
        counts["bogus"]
        + counts["missing"]
        + counts["trimLoose"]
        + counts["cutShort"]
        + counts["overlap"]
        + counts["backfillStaged"]
        + counts["backfillAutoApplied"]
    ) > 0
    report = {
        "ok": True,
        "skipped": False,
        "date": target_date,
        "generatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "elapsedSec": round(time.perf_counter() - t0, 2),
        "sessions": [{"id": s.get("id"), "name": s.get("name")} for s in day_sessions],
        "scorecard": {
            **counts,
            "cleanRatePct": clean_pct,
            "missedAutoEvents": len(missed_events),
            "reclaimableDeadSec": round(total_dead_saved, 1),
        },
        "needsReview": needs_review,
        "hybrid": hybrid_summary,
        "sets": audited_sets,
        "missedAutoclips": missed_events,
    }

    md_lines = [
        f"# Armory Auto-Clip Audit — {target_date}",
        f"- **Sessions:** {', '.join(str(s.get('name') or 'Strength') for s in day_sessions)}",
        (
            f"- **Sets Audited:** {counts['totalSets']} | **Clean:** {counts['ok']} ({clean_pct}%) | "
            f"**Loose Trim:** {counts['trimLoose']} | **Cut Short:** {counts['cutShort']} | "
            f"**Overlap:** {counts['overlap']} | **Bogus Non-Lift:** {counts['bogus']} | **Missing:** {counts['missing']}"
        ),
        f"- **Reclaimable Dead Time:** {round(total_dead_saved, 1)}s | **Runtime:** {report['elapsedSec']}s",
        "",
        "| Ex | Set | Status | Clip | Dur | Suggested | Logged / Auto Reps | Detector | Notes |",
        "|---|---|---|---|---:|---|---|---|---|",
    ]
    for row in audited_sets:
        sug = (
            f"{row.get('suggestStartSec')}..{row.get('suggestEndSec')}s"
            if row.get("suggestStartSec") is not None
            else "—"
        )
        rep_cmp = f"{row.get('loggedReps') if row.get('loggedReps') is not None else '—'} / {row.get('repsDetected') if row.get('repsDetected') is not None else '—'}"
        md_lines.append(
            f"| {row['exName']} | {row['setLabel']} | {row['status']} | {row['fileName'] or '—'} | {row['clipDurSec']}s | {sug} | {rep_cmp} | {row.get('detector','—')} | {row['reason']} |"
        )
    md_text = "\n".join(md_lines) + "\n"

    # Self-learning archive loop: sync manual trims + harvest verified clean exact-rep clips into Golden Clips
    synced_trims = 0
    harvested_clean = 0
    cal_summary: dict[str, Any] = {}
    try:
        synced_trims = pc.sync_manual_trims_to_ground_truth(root)
        harvested_clean = pc.harvest_verified_audit_clips(root, report)
        prof_path = root / "calibration" / "pose_profiles.json"
        gt_path = root / "audits" / "ground_truth_index.json"
        trims_path = root / "calibration" / "manual_trims.jsonl"
        prof_mtime = prof_path.stat().st_mtime if prof_path.is_file() else 0.0
        gt_stale = gt_path.is_file() and gt_path.stat().st_mtime > prof_mtime
        trims_stale = trims_path.is_file() and trims_path.stat().st_mtime > prof_mtime
        if rebuild_profiles and (synced_trims > 0 or harvested_clean > 0 or not prof_path.is_file() or gt_stale or trims_stale):
            cal_doc = pc.build_pose_profiles(root, save=True)
            profs = cal_doc.get("profiles") if isinstance(cal_doc.get("profiles"), dict) else {}
            active_ex = {str(k).split("|", 1)[0] for k, v in profs.items() if isinstance(v, dict) and v.get("active")}
            cal_summary = {
                "syncedManualTrims": synced_trims,
                "harvestedCleanClips": harvested_clean,
                "goldenClips": int(cal_doc.get("goldenClips") or 0),
                "calibratedExercises": len(active_ex),
                "rebuilt": True,
            }
        else:
            cal_summary = {
                "syncedManualTrims": synced_trims,
                "harvestedCleanClips": harvested_clean,
                "rebuilt": False,
            }
    except Exception as exc:
        cal_summary = {"syncedManualTrims": synced_trims, "harvestedCleanClips": harvested_clean, "error": str(exc)}
    report["calibration"] = cal_summary
    if hybrid_summary.get("enabled"):
        md_text += (
            f"\n- **Overnight Hybrid ({hybrid_summary.get('model')}):** checked {hybrid_summary.get('clipsChecked', 0)} clip(s) "
            f"-> {hybrid_summary.get('startAdjusted', 0)} start trim(s), {hybrid_summary.get('repsAdjusted', 0)} rep blend(s), "
            f"{hybrid_summary.get('rescuedByM', 0)} rescued, {hybrid_summary.get('guardBlocked', 0)} start-guard block(s)\n"
        )
    if cal_summary.get("goldenClips") is not None:
        md_text += (
            f"\n- **Archive Calibration:** +{synced_trims} manual trim(s), +{harvested_clean} verified clean clip(s) "
            f"-> {cal_summary.get('goldenClips', 0)} golden clips / {cal_summary.get('calibratedExercises', 0)} exercises\n"
        )

    (audits_dir / f"{target_date}_clip_audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (audits_dir / f"{target_date}_clip_audit.md").write_text(md_text, encoding="utf-8")
    try:
        ca.backfill_clips_directory(
            clips_root=root / "clips",
            drive_backup_dir=backup_dir / "Clips",
            force=False,
            day_filter=target_date,
            progress_every=0,
        )
    except Exception:
        pass
    return report


def recent_strength_dates(
    backup_dir: Path,
    count: int = 10,
    *,
    include_today: bool = False,
) -> list[str]:
    latest = backup_dir / "armory-fit-latest.json"
    if not latest.is_file():
        return []
    try:
        doc = json.loads(latest.read_text(encoding="utf-8"))
    except Exception:
        return []
    today_str = datetime.now().strftime("%Y-%m-%d")
    seen: set[str] = set()
    dates: list[str] = []
    for s in sorted((doc.get("sessions") or []), key=lambda x: x.get("startMs") or 0, reverse=True):
        if not isinstance(s, dict) or not s.get("startMs"):
            continue
        if not any(st.get("done") for ex in (s.get("exs") or []) for st in (ex.get("sets") or [])):
            continue
        d_str = _local_day(s["startMs"])
        if not include_today and d_str == today_str:
            continue
        if d_str not in seen:
            seen.add(d_str)
            dates.append(d_str)
            if len(dates) >= count:
                break
    return dates


def queue_morning_notify(report: dict[str, Any], *, root: Path = DEFAULT_ROOT) -> Path | None:
    if report.get("skipped"):
        return None
    audits_dir = root / "audits"
    audits_dir.mkdir(parents=True, exist_ok=True)
    sc = report.get("scorecard") or {}
    d_str = str(report.get("date") or "")
    cut_ov = int(sc.get("cutShort") or 0) + int(sc.get("overlap") or 0)
    bf_staged = int(sc.get("backfillStaged") or 0)
    bf_auto = int(sc.get("backfillAutoApplied") or 0)
    trust = bm.load_trust_state(root)
    bf_note = ""
    if bf_staged > 0:
        bf_note = f" · {bf_staged} missed set(s) staged for review"
    elif bf_auto > 0:
        bf_note = f" · {bf_auto} missed set(s) auto-attached"
    trust_note = f" · Trust {trust.get('cleanStreak', 0)}/{trust.get('autoThreshold', 10)} ({trust.get('mode', 'review')})"
    api_note = ""
    try:
        u = ll.summarize_gemini_usage(root, date_str=d_str or None)
        if int(u.get("todayCalls") or 0) > 0 or int(u.get("monthCalls") or 0) > 0:
            api_note = (
                f" · Gemini API: {u['todayCalls']} call(s)"
                f" (~${u['todayUsd']:.3f} today / ~${u['monthUsd']:.2f} MTD)"
            )
    except Exception:
        pass
    pending = {
        "date": d_str,
        "title": f"Armory Clip Audit ({d_str}): {sc.get('ok', 0)}/{sc.get('totalSets', 0)} clean",
        "message": (
            f"Clean {sc.get('cleanRatePct', 0)}% · Loose {sc.get('trimLoose', 0)} "
            f"· Cut/Overlap {cut_ov} · Bogus {sc.get('bogus', 0)} · Missing {sc.get('missing', 0)}"
            f"{bf_note}{trust_note}{api_note} · Tap to watch & review."
        ),
        "url": f"{DEFAULT_LAN_BASE}/clip-audit/{d_str}",
        "tags": "movie_camera,clipboard" if not report.get("needsReview") else "warning,movie_camera",
    }
    out = audits_dir / "pending_morning_clip_notify.json"
    out.write_text(json.dumps(pending, indent=2), encoding="utf-8")
    return out


def deliver_pending_notify(
    *,
    root: Path = DEFAULT_ROOT,
    ntfy_script: Path = DEFAULT_NTFY_SCRIPT,
    dry_run: bool = False,
) -> bool:
    pending_path = root / "audits" / "pending_morning_clip_notify.json"
    if not pending_path.is_file():
        # Even on rest / non-audit days, send a concise 1-line summary if yesterday spent Gemini API calls
        y_str = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        notified_path = root / "audits" / "gemini_usage_notified.json"
        try:
            u_y = ll.summarize_gemini_usage(root, date_str=y_str)
            seen_doc = json.loads(notified_path.read_text(encoding="utf-8")) if notified_path.is_file() else {}
            if isinstance(seen_doc, dict) and seen_doc.get("lastDate") == y_str:
                return False
            if int(u_y.get("todayCalls") or 0) <= 0:
                return False
        except Exception:
            return False
        if dry_run:
            return True
        if not Path(ntfy_script).is_file():
            return False
        cmd_u = [
            sys.executable,
            str(ntfy_script),
            "--topic",
            DEFAULT_NTFY_TOPIC,
            "--title",
            f"Armory Gemini API Usage ({y_str})",
            "--tags",
            "money_with_wings,sparkles",
            "--url",
            f"{DEFAULT_LAN_BASE}/api/gemini/usage",
            "--message",
            f"{u_y['todayCalls']} call(s) (~${u_y['todayUsd']:.3f} today / ~${u_y['monthUsd']:.2f} MTD · cap ${u_y['dailyCapUsd']:.2f}/day).",
        ]
        res_u = subprocess.run(cmd_u, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=25)
        if res_u.returncode == 0:
            try:
                notified_path.parent.mkdir(parents=True, exist_ok=True)
                notified_path.write_text(json.dumps({"lastDate": y_str}), encoding="utf-8")
            except OSError:
                pass
            return True
        return False
    try:
        data = json.loads(pending_path.read_text(encoding="utf-8"))
    except Exception:
        return False
    if dry_run:
        return True
    if not Path(ntfy_script).is_file():
        print(f"send_ntfy.py not found: {ntfy_script}")
        return False
    cmd = [
        sys.executable,
        str(ntfy_script),
        "--topic",
        DEFAULT_NTFY_TOPIC,
        "--title",
        str(data.get("title") or "Armory Clip Audit"),
        "--tags",
        str(data.get("tags") or "movie_camera"),
        "--url",
        str(data.get("url") or f"{DEFAULT_LAN_BASE}/clip-audit"),
        "--message",
        str(data.get("message") or ""),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=25)
    if res.returncode != 0:
        print(f"send_ntfy.py failed (rc={res.returncode}): {res.stderr or res.stdout}")
        return False
    pending_path.unlink(missing_ok=True)
    return True


def main() -> int:
    if os.name == "nt":
        try:
            import ctypes as _ct
            _k32 = _ct.windll.kernel32
            _k32.GetCurrentProcess.restype = _ct.c_void_p
            _k32.SetPriorityClass.argtypes = [_ct.c_void_p, _ct.c_uint32]
            _k32.SetPriorityClass.restype = _ct.c_int
            _k32.SetPriorityClass(_k32.GetCurrentProcess(), 0x00004000)
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="Nightly Armory Fit Auto-Clip Audit")
    ap.add_argument("--date", help="YYYY-MM-DD (defaults to yesterday)")
    ap.add_argument("--last-n", type=int, default=0, help="Audit the N most recent strength workout dates")
    ap.add_argument("--include-today", action="store_true", help="Include today's date when using --last-n")
    ap.add_argument("--generate-missing", action="store_true", help="Cut missing sets from DVR tape when available")
    ap.add_argument("--stage-backfills", action="store_true", help="Stage (or trust-gated auto-attach) missing set clips from DVR tape")
    ap.add_argument("--auto-queue", action="store_true", help="Queue morning ntfy summary if workout ran")
    ap.add_argument("--deliver-pending", action="store_true", help="Deliver queued morning ntfy summary")
    ap.add_argument("--hybrid-model", default="yolo11m-pose.pt", help="Optional sequential Pass-2 pose model for hybrid overnight polish")
    ap.add_argument("--no-hybrid", action="store_true", help="Disable Pass-2 hybrid refinement (Pass-1 only)")
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--backup-dir", default=str(DEFAULT_BACKUP_DIR))
    args = ap.parse_args()

    hybrid_arg = None if args.no_hybrid else (args.hybrid_model or None)
    root = Path(args.root)
    backup_dir = Path(args.backup_dir)
    if args.deliver_pending:
        sent = deliver_pending_notify(root=root)
        print("Delivered pending clip audit notify:" if sent else "No pending clip audit notify.")
        return 0

    if args.last_n and args.last_n > 0:
        dates = recent_strength_dates(backup_dir, args.last_n, include_today=args.include_today)
        if not dates:
            print("No recent strength sessions found in backup.")
            return 0
        ran_any = False
        for d in dates:
            rep = run_clip_audit(
                d,
                root=root,
                backup_dir=backup_dir,
                generate_missing=args.generate_missing,
                stage_backfills=args.stage_backfills,
                rebuild_profiles=False,
                hybrid_model=hybrid_arg,
            )
            if rep.get("skipped"):
                print(f"[{d}] Skipped: {rep.get('reason')}")
                continue
            ran_any = True
            sc = rep["scorecard"]
            print(
                f"[{d}] Audited {sc['totalSets']} sets: "
                f"OK={sc['ok']} TRIM_LOOSE={sc['trimLoose']} CUT_SHORT={sc['cutShort']} "
                f"OVERLAP={sc['overlap']} BOGUS={sc['bogus']} MISSING={sc['missing']} "
                f"({sc['cleanRatePct']}% clean, {sc['reclaimableDeadSec']}s reclaimable)"
            )
        if ran_any:
            cal_doc = pc.build_pose_profiles(root, save=True)
            profs = cal_doc.get("profiles") if isinstance(cal_doc.get("profiles"), dict) else {}
            active_ex = {str(k).split("|", 1)[0] for k, v in profs.items() if isinstance(v, dict) and v.get("active")}
            print(f"[Calibration] Rebuilt pose_profiles.json -> {cal_doc.get('goldenClips', 0)} golden clips / {len(active_ex)} active exercises")
        return 0

    target_date = args.date or (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    report = run_clip_audit(
        target_date,
        root=root,
        backup_dir=backup_dir,
        generate_missing=args.generate_missing,
        stage_backfills=args.stage_backfills,
        hybrid_model=hybrid_arg,
    )
    if report.get("skipped"):
        print(f"[{target_date}] Skipped: {report.get('reason')}")
        return 0
    if args.auto_queue:
        queue_morning_notify(report, root=root)
    sc = report["scorecard"]
    print(
        f"[{target_date}] Audited {sc['totalSets']} sets: "
        f"OK={sc['ok']} TRIM_LOOSE={sc['trimLoose']} CUT_SHORT={sc['cutShort']} "
        f"OVERLAP={sc['overlap']} BOGUS={sc['bogus']} MISSING={sc['missing']} "
        f"({sc['cleanRatePct']}% clean, {sc['reclaimableDeadSec']}s reclaimable)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
