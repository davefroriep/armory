"""Overnight Post-Workout Auto-Clipper & Exercise Link Audit for The Armory.

Runs at 02:35 AM daily via Windows Scheduled Task (`ArmoryClipNightlyAudit`):
  1. Smart-skips rest / non-strength days (zero GPU work, zero morning alert).
  2. Reads Armory Fit backup (`armory-fit-latest.json` + daily snapshots),
     `S:\\ArmoryCam\\clips\\index.jsonl`, and `S:\\ArmoryCam\\audits\\missed_autoclips.jsonl`.
  3. Audits every completed set of every exercise for that day:
     - `MISSING_CLIP`: completed set has no linked clip or file missing on disk.
     - `BOGUS_NON_LIFT`: GPU YOLO11n-Pose + bar_tracker find no valid lift / stationary
       work inside the clip (catches walking around, sitting idle, typing at OptiPlex, etc.).
     - `TRIM_LOOSE`: valid lift found, but `leadDeadSec >= 4.5s` or `tailDeadSec >= 3.5s`.
     - `OK`: crisp, verified exercise clip.
  4. Renders 5-frame visual proof strips into `S:\\ArmoryCam\\audits\\clip_proofs\\` for
     every flagged (`BOGUS_NON_LIFT` or `TRIM_LOOSE`) clip.
  5. Writes `S:\\ArmoryCam\\audits\\YYYY-MM-DD_clip_audit.{json,md}` and optionally
     queues `pending_morning_clip_notify.json` for 07:32 AM `ntfy` delivery (`--deliver-pending`).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
import subprocess
import sys
import time
from typing import Any

import cv2
import numpy as np

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

import bar_tracker as bt  # noqa: E402
import lift_detector as ld  # noqa: E402

DEFAULT_ROOT = Path(r"S:\ArmoryCam")
DEFAULT_BACKUP_DIR = Path(r"J:\My Drive\Backups\ArmoryFit Backup")
DEFAULT_NTFY_SCRIPT = Path(r"C:\Users\davef\.gemini\config\skills\ntfy-alerts\scripts\send_ntfy.py")
DEFAULT_LAN_BASE = "http://192.168.1.152:8766"
DEFAULT_NTFY_TOPIC = "FroriepAntigravity"

_TIME_HOLD_IDS = {"triceps-isometric-hold", "dead-hang"}


def _local_day(ms: int | float) -> str:
    return datetime.fromtimestamp(float(ms) / 1000.0).strftime("%Y-%m-%d")


def _load_backup_doc(backup_dir: Path, target_date: str) -> dict[str, Any] | None:
    candidates = [
        backup_dir / "armory-fit-latest.json",
        backup_dir / f"armory-fit-{target_date}.json",
    ]
    merged: dict[str, Any] | None = None
    sessions_by_id: dict[str, dict[str, Any]] = {}
    videos_by_id: dict[str, dict[str, Any]] = {}
    for p in candidates:
        if not p.is_file():
            continue
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if merged is None:
            merged = dict(doc)
        for s in doc.get("sessions") or []:
            if isinstance(s, dict) and s.get("id"):
                sessions_by_id[str(s["id"])] = s
        for v in doc.get("videos") or []:
            if isinstance(v, dict) and v.get("id"):
                videos_by_id[str(v["id"])] = v
    if merged is None:
        return None
    merged["sessions"] = list(sessions_by_id.values())
    merged["videos"] = list(videos_by_id.values())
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
    if lan_url.startswith("/clips/"):
        rel = lan_url[len("/clips/"):].lstrip("/\\")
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
        if "smith wide" in cam:
            return "cable_stack_wide"
        if "smith cam" in cam:
            return "marcy_cable_stack"
        if "leg machine" in cam:
            return "marcy_cable_stack_leg"
        if "rack cam" in cam or not cam:
            return "cable_stack"
    if "smith" in ex or "calf-raise" in ex:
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
            col = (80, 230, 120) if in_keep else ((60, 80, 240) if status == "BOGUS_NON_LIFT" else (40, 190, 250))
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


def audit_single_clip(
    video_path: Path,
    *,
    ex_id: str,
    camera: str,
    ex_name: str,
) -> dict[str, Any]:
    """Run GPU YOLO-Pose + station bar/cable tracker on a saved clip and classify OK / TRIM_LOOSE / BOGUS_NON_LIFT."""
    dur_s = _probe_clip_dur(video_path)
    if dur_s < 2.0:
        return {
            "status": "BOGUS_NON_LIFT",
            "clipDurSec": dur_s,
            "reason": "Clip unreadable or < 2s",
            "detector": "probe",
        }

    is_hold = ex_id in _TIME_HOLD_IDS
    station = _station_for_clip(ex_id, camera)
    bar_res: dict[str, Any] | None = None
    if station and not is_hold:
        try:
            bar_res = bt.detect_bar_lift_bounds(video_path, station, use_nvdec=True)
        except Exception:
            bar_res = None

    pose_blk: dict[str, Any] | None = None
    try:
        pose_blk = ld.detect_lift_bounds_in_video(video_path, sample_hz=2.5)
    except Exception:
        pose_blk = None

    db_pose_blk: dict[str, Any] | None = None
    is_db_move = any(k in ex_id.lower() or k in ex_name.lower() for k in ("dumbbell", "db ", "lateral-raise", "curl", "rear-delt"))
    if bar_res is None and pose_blk is None and is_db_move:
        try:
            db_sets = bt.detect_pose_rep_sets(video_path, min_reps=2.0)
            if db_sets:
                db_pose_blk = max(db_sets, key=lambda s: float(s.get("durationSec") or 0.0))
        except Exception:
            db_pose_blk = None

    # Choose best authoritative detection
    chosen: dict[str, Any] | None = None
    detector = "none"
    if bar_res and float(bar_res.get("repCount") or 0.0) >= 2.5:
        chosen = bar_res
        detector = "bar_marker" if bar_res.get("markerUsed") else f"flow:{station}"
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
            "detector": "none",
            "reason": "No lifting rep cycles or stationary brace detected (likely walk-by, sitting idle, or OptiPlex).",
        }

    if is_hold:
        # Isometric primer holds should span a real stationary hold (>= 12s)
        if float(chosen.get("durationSec") or 0.0) < 12.0:
            return {
                "status": "BOGUS_NON_LIFT",
                "clipDurSec": dur_s,
                "repsDetected": 0.0,
                "detector": detector,
                "reason": "Hold duration < 12s — likely setup or walk-by.",
            }

    s_sec = float(chosen["startSec"])
    e_sec = float(chosen["endSec"])
    lead_dead = round(max(0.0, s_sec), 2)
    tail_dead = round(max(0.0, dur_s - e_sec), 2)
    reps = float(chosen.get("repCount") or 0.0)

    if lead_dead >= 4.5 or tail_dead >= 3.5:
        reasons: list[str] = []
        if lead_dead >= 4.5:
            reasons.append(f"{lead_dead:.1f}s dead lead-in")
        if tail_dead >= 3.5:
            reasons.append(f"{tail_dead:.1f}s dead tail")
        return {
            "status": "TRIM_LOOSE",
            "clipDurSec": dur_s,
            "suggestStartSec": round(s_sec, 2),
            "suggestEndSec": round(e_sec, 2),
            "suggestDurSec": round(max(0.0, e_sec - s_sec), 2),
            "leadDeadSec": lead_dead,
            "tailDeadSec": tail_dead,
            "repsDetected": reps,
            "detector": detector,
            "markerUsed": bool(bar_res.get("markerUsed")) if bar_res else False,
            "reason": "Loose trim: " + " + ".join(reasons),
        }

    return {
        "status": "OK",
        "clipDurSec": dur_s,
        "suggestStartSec": round(s_sec, 2),
        "suggestEndSec": round(e_sec, 2),
        "leadDeadSec": lead_dead,
        "tailDeadSec": tail_dead,
        "repsDetected": reps,
        "detector": detector,
        "markerUsed": bool(bar_res.get("markerUsed")) if bar_res else False,
        "reason": "Clean lift window",
    }


def _human_ex_name(ex_id: str, file_name: str = "", custom_names: dict[str, str] | None = None) -> str:
    if custom_names and ex_id in custom_names and custom_names[ex_id].strip():
        return custom_names[ex_id].strip()
    if file_name:
        stem = Path(file_name).stem
        parts = stem.split("_")
        # Strip trailing _HHMMSS_hex6
        if len(parts) >= 3 and parts[-2].isdigit() and len(parts[-2]) == 6:
            return " ".join(parts[:-2]).replace("-", " ")
    return ex_id.replace("-", " ").title()


def run_clip_audit(
    target_date: str,
    *,
    root: Path = DEFAULT_ROOT,
    backup_dir: Path = DEFAULT_BACKUP_DIR,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    audits_dir = root / "audits"
    clips_root = root / "clips"
    proofs_dir = audits_dir / "clip_proofs"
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
    custom_ex_names = {
        str(e["id"]): str(e["name"])
        for e in (backup.get("exercises") or [])
        if isinstance(e, dict) and e.get("id") and e.get("name")
    }
    clip_idx = _load_clip_index(clips_root)
    missed_events = _load_missed_autoclips(audits_dir, target_date)

    audited_sets: list[dict[str, Any]] = []
    counts = {"totalSets": 0, "ok": 0, "trimLoose": 0, "bogus": 0, "missing": 0}
    total_dead_saved = 0.0

    for sess in sorted(day_sessions, key=lambda x: x.get("startMs", 0)):
        sess_name = str(sess.get("name") or "Strength")
        sess_id = str(sess.get("id") or "")
        for ex_i, se in enumerate(sess.get("exs") or []):
            ex_id = str(se.get("exId") or "")
            work_n = 0
            for st in se.get("sets") or []:
                is_w = st.get("kind") == "w"
                if not is_w:
                    work_n += 1
                if not st.get("done"):
                    continue
                set_lbl = "Warm-up" if is_w else f"Set {work_n}"
                counts["totalSets"] += 1
                vids = [videos_by_id[vid] for vid in (st.get("vids") or []) if vid in videos_by_id]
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

                if not resolved_files:
                    counts["missing"] += 1
                    audited_sets.append({
                        "sessionId": sess_id,
                        "sessionName": sess_name,
                        "exOrder": ex_i + 1,
                        "exId": ex_id,
                        "exName": ex_name,
                        "setId": str(st.get("id") or ""),
                        "setLabel": set_lbl,
                        "status": "MISSING_CLIP",
                        "camera": "",
                        "fileName": "",
                        "lanUrl": "",
                        "clipDurSec": 0.0,
                        "reason": "Completed set has no clip linked/on disk.",
                    })
                    continue

                vm0, cp0 = resolved_files[0]
                cam0 = str(vm0.get("camera") or "")
                idx_row = clip_idx.get(cp0.name, {})
                res = audit_single_clip(cp0, ex_id=ex_id, camera=cam0, ex_name=ex_name)
                status = res["status"]
                proof_name = ""
                if status == "OK":
                    counts["ok"] += 1
                elif status == "TRIM_LOOSE":
                    counts["trimLoose"] += 1
                    total_dead_saved += float(res.get("leadDeadSec") or 0.0) + float(res.get("tailDeadSec") or 0.0)
                    proof_name = f"{target_date}_{cp0.stem}.jpg"
                    _render_proof_strip(
                        cp0,
                        proofs_dir / proof_name,
                        status,
                        f"{ex_name} {set_lbl} | {res['reason']} | keep {res['suggestStartSec']:.1f}..{res['suggestEndSec']:.1f}s",
                        suggest_range=(float(res["suggestStartSec"]), float(res["suggestEndSec"])),
                    )
                else:
                    counts["bogus"] += 1
                    proof_name = f"{target_date}_{cp0.stem}.jpg"
                    _render_proof_strip(
                        cp0,
                        proofs_dir / proof_name,
                        status,
                        f"BOGUS: {ex_name} {set_lbl} ({cp0.name})",
                    )

                audited_sets.append({
                    "sessionId": sess_id,
                    "sessionName": sess_name,
                    "exOrder": ex_i + 1,
                    "exId": ex_id,
                    "exName": ex_name,
                    "setId": str(st.get("id") or ""),
                    "setLabel": set_lbl,
                    "status": status,
                    "camera": cam0,
                    "allCameras": [str(vm.get("camera") or "") for vm, _ in resolved_files],
                    "fileName": cp0.name,
                    "lanUrl": str(vm0.get("lanUrl") or f"/clips/{target_date}/{cp0.name}"),
                    "autoClip": bool(idx_row.get("autoClip", True)),
                    "proofImage": proof_name,
                    **res,
                })

    tot = max(1, counts["totalSets"])
    clean_pct = round(100.0 * counts["ok"] / tot, 1)
    needs_review = (counts["bogus"] + counts["missing"] + counts["trimLoose"]) > 0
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
        "sets": audited_sets,
        "missedAutoclips": missed_events,
    }

    md_lines = [
        f"# Armory Auto-Clip Audit — {target_date}",
        f"- **Sessions:** {', '.join(str(s.get('name') or 'Strength') for s in day_sessions)}",
        f"- **Sets Audited:** {counts['totalSets']} | **Clean:** {counts['ok']} ({clean_pct}%) | **Loose Trim:** {counts['trimLoose']} | **Bogus Non-Lift:** {counts['bogus']} | **Missing:** {counts['missing']}",
        f"- **Reclaimable Dead Time:** {round(total_dead_saved, 1)}s | **Runtime:** {report['elapsedSec']}s",
        "",
        "| Ex | Set | Status | Clip | Dur | Suggested | Detector | Notes |",
        "|---|---|---|---|---:|---|---|---|",
    ]
    for row in audited_sets:
        sug = (
            f"{row.get('suggestStartSec')}..{row.get('suggestEndSec')}s"
            if row.get("suggestStartSec") is not None
            else "—"
        )
        md_lines.append(
            f"| {row['exName']} | {row['setLabel']} | {row['status']} | {row['fileName'] or '—'} | {row['clipDurSec']}s | {sug} | {row.get('detector','—')} | {row['reason']} |"
        )
    md_text = "\n".join(md_lines) + "\n"

    (audits_dir / f"{target_date}_clip_audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (audits_dir / f"{target_date}_clip_audit.md").write_text(md_text, encoding="utf-8")
    return report


def queue_morning_notify(report: dict[str, Any], *, root: Path = DEFAULT_ROOT) -> Path | None:
    if report.get("skipped"):
        return None
    audits_dir = root / "audits"
    audits_dir.mkdir(parents=True, exist_ok=True)
    sc = report.get("scorecard") or {}
    d_str = str(report.get("date") or "")
    pending = {
        "date": d_str,
        "title": f"Armory Clip Audit ({d_str}): {sc.get('ok', 0)}/{sc.get('totalSets', 0)} clean",
        "message": (
            f"Clean {sc.get('cleanRatePct', 0)}% · Loose {sc.get('trimLoose', 0)} "
            f"· Bogus {sc.get('bogus', 0)} · Missing {sc.get('missing', 0)} "
            f"({sc.get('reclaimableDeadSec', 0)}s dead time)"
        ),
        "url": f"{DEFAULT_LAN_BASE}/clip-audit/{d_str}",
        "tags": "movie_camera,clipboard" if not report.get("needsReview") else "warning,movie_camera",
    }
    out = audits_dir / "pending_morning_clip_notify.json"
    out.write_text(json.dumps(pending, indent=2), encoding="utf-8")
    return out


def deliver_pending_notify(*, root: Path = DEFAULT_ROOT) -> bool:
    pending_path = root / "audits" / "pending_morning_clip_notify.json"
    if not pending_path.is_file():
        return False
    try:
        data = json.loads(pending_path.read_text(encoding="utf-8"))
    except Exception:
        return False
    if DEFAULT_NTFY_SCRIPT.is_file():
        cmd = [
            sys.executable,
            str(DEFAULT_NTFY_SCRIPT),
            "--topic",
            DEFAULT_NTFY_TOPIC,
            "--title",
            str(data.get("title") or "Armory Clip Audit"),
            "--tags",
            str(data.get("tags") or "movie_camera"),
            "--click",
            str(data.get("url") or f"{DEFAULT_LAN_BASE}/clip-audit"),
            str(data.get("message") or ""),
        ]
        subprocess.run(cmd, check=False, timeout=20)
    pending_path.unlink(missing_ok=True)
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="Nightly Armory Fit Auto-Clip Audit")
    ap.add_argument("--date", help="YYYY-MM-DD (defaults to yesterday)")
    ap.add_argument("--auto-queue", action="store_true", help="Queue morning ntfy summary if workout ran")
    ap.add_argument("--deliver-pending", action="store_true", help="Deliver queued morning ntfy summary")
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--backup-dir", default=str(DEFAULT_BACKUP_DIR))
    args = ap.parse_args()

    root = Path(args.root)
    if args.deliver_pending:
        sent = deliver_pending_notify(root=root)
        print("Delivered pending clip audit notify:" if sent else "No pending clip audit notify.")
        return 0

    target_date = args.date or (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    report = run_clip_audit(target_date, root=root, backup_dir=Path(args.backup_dir))
    if report.get("skipped"):
        print(f"[{target_date}] Skipped: {report.get('reason')}")
        return 0
    if args.auto_queue:
        queue_morning_notify(report, root=root)
    sc = report["scorecard"]
    print(
        f"[{target_date}] Audited {sc['totalSets']} sets: "
        f"OK={sc['ok']} TRIM_LOOSE={sc['trimLoose']} BOGUS={sc['bogus']} MISSING={sc['missing']} "
        f"({sc['cleanRatePct']}% clean, {sc['reclaimableDeadSec']}s reclaimable)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
