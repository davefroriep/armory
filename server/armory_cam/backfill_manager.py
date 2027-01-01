"""Staged Nightly Backfill Manager, 10-Hit Trust Ladder & Phone Pending-Attach Queue.

Implements Option A (staged review & 1-tap approve) by default, learns from every
approval, trim adjustment, rejection, or criticism in `backfill_feedback.jsonl`,
and auto-graduates to Option B (`auto` mode for strictly `OK` candidates) after
10 consecutive 100% clean hits — immediately demoting back to `review` on any
rejection, criticism, or >1.0s trim correction.
"""

from __future__ import annotations

import base64
from datetime import datetime
import json
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable, Sequence
import uuid

import cv2
from flask import Response, jsonify, request

try:
    from . import station_config as sc
except ImportError:
    import station_config as sc  # type: ignore[no-redef]


DEFAULT_AUTO_THRESHOLD = 10
DEFAULT_LAN_BASE = "http://192.168.1.152:8766"
_SLUG_RE = re.compile(r"^[A-Za-z0-9._-]{4,64}$")
def _state_file_lock(root: Path):
    try:
        from .file_locks import InterProcessFileLock
    except ImportError:
        from file_locks import InterProcessFileLock  # type: ignore[no-redef]
    return InterProcessFileLock(Path(root) / "audits" / ".backfill_state.lock", timeout_sec=15.0)


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _atomic_write_json(path: Path, obj: Any) -> None:
    try:
        from .file_locks import atomic_write_json
    except ImportError:
        from file_locks import atomic_write_json  # type: ignore[no-redef]
    atomic_write_json(path, obj, indent=2)


def _read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def trust_state_path(root: Path) -> Path:
    return Path(root) / "audits" / "backfill_trust_state.json"


def feedback_log_path(root: Path) -> Path:
    return Path(root) / "audits" / "backfill_feedback.jsonl"


def pending_attach_path(root: Path) -> Path:
    return Path(root) / "audits" / "pending_phone_attachments.json"


def _default_trust_state() -> dict[str, Any]:
    return {
        "mode": "review",
        "autoThreshold": DEFAULT_AUTO_THRESHOLD,
        "cleanStreak": 0,
        "totalApproved": 0,
        "totalCleanApproved": 0,
        "totalRejected": 0,
        "totalCriticized": 0,
        "autoGraduatedAt": None,
        "lastResetReason": "",
        "updatedAt": "",
        "history": [],
    }


def load_trust_state(root: Path) -> dict[str, Any]:
    with _state_file_lock(root):
        raw = _read_json(trust_state_path(root), None)
        base = _default_trust_state()
        if isinstance(raw, dict):
            base.update(raw)
        if base.get("mode") not in ("review", "auto"):
            base["mode"] = "review"
        try:
            base["autoThreshold"] = max(1, int(base.get("autoThreshold") or DEFAULT_AUTO_THRESHOLD))
        except (TypeError, ValueError):
            base["autoThreshold"] = DEFAULT_AUTO_THRESHOLD
        for k in ("cleanStreak", "totalApproved", "totalCleanApproved", "totalRejected", "totalCriticized"):
            try:
                base[k] = max(0, int(base.get(k) or 0))
            except (TypeError, ValueError):
                base[k] = 0
        if not isinstance(base.get("history"), list):
            base["history"] = []
        return base


def save_trust_state(root: Path, state: dict[str, Any]) -> dict[str, Any]:
    with _state_file_lock(root):
        state["updatedAt"] = _now_iso()
        if isinstance(state.get("history"), list) and len(state["history"]) > 40:
            state["history"] = state["history"][-40:]
        _atomic_write_json(trust_state_path(root), state)
        return state


def set_trust_mode(
    root: Path,
    *,
    mode: str | None = None,
    reset_streak: bool = False,
    reason: str = "",
) -> dict[str, Any]:
    with _state_file_lock(root):
        st = load_trust_state(root)
        if mode in ("review", "auto"):
            st["mode"] = mode
            if mode == "review":
                st["lastResetReason"] = reason or "Switched to Manual Review (Option A)"
            elif mode == "auto" and not st.get("autoGraduatedAt"):
                st["autoGraduatedAt"] = _now_iso()
        if reset_streak:
            st["cleanStreak"] = 0
            st["lastResetReason"] = reason or "Streak reset manually"
            if st["mode"] == "auto" and mode != "auto":
                st["mode"] = "review"
        return save_trust_state(root, st)


def load_resolved_backfill_keys(root: Path) -> set[tuple[str, str]]:
    """Return `(sessionId, setId)` pairs Dave already approved or rejected so nightly never re-stages them."""
    p = feedback_log_path(root)
    if not p.is_file():
        return set()
    resolved: set[tuple[str, str]] = set()
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except Exception:
            continue
        sid = str(row.get("sessionId") or "").strip()
        set_id = str(row.get("setId") or "").strip()
        dec = str(row.get("decision") or "").strip()
        if sid and set_id and dec in ("approve", "reject", "confirm_auto"):
            resolved.add((sid, set_id))
    return resolved


def _clean_reasons(reasons: Sequence[str] | None) -> list[str]:
    out: list[str] = []
    for r in reasons or ():
        s = str(r or "").strip()
        if s and s != "clean" and s not in out:
            out.append(s)
    return out


def record_backfill_decision(
    root: Path,
    *,
    decision: str,
    date_str: str,
    session_id: str,
    ex_id: str,
    ex_name: str,
    set_id: str,
    set_key: str,
    set_label: str,
    auto_status: str = "",
    auto_method: str = "",
    auto_start_ms: int | None = None,
    auto_end_ms: int | None = None,
    approved_start_ms: int | None = None,
    approved_end_ms: int | None = None,
    trim_delta_start_sec: float = 0.0,
    trim_delta_end_sec: float = 0.0,
    logged_reps: float | int | None = None,
    auto_reps: float | int | None = None,
    gt_reps: float | int | None = None,
    reasons: Sequence[str] | None = None,
    note: str = "",
    primary_camera: str = "",
    cameras: Sequence[str] = (),
    file_name: str = "",
) -> tuple[bool, dict[str, Any]]:
    """Log feedback to `backfill_feedback.jsonl` and update the 10-hit trust ladder."""
    clean_rs = _clean_reasons(reasons)
    clean_note = str(note or "").strip()
    d_s = round(float(trim_delta_start_sec or 0.0), 2)
    d_e = round(float(trim_delta_end_sec or 0.0), 2)

    if decision == "approve":
        clean_hit = (
            (not clean_rs)
            and (not clean_note)
            and abs(d_s) <= 1.0
            and abs(d_e) <= 1.0
        )
    elif decision == "confirm_auto":
        clean_hit = (not clean_rs) and (not clean_note)
    else:
        clean_hit = False

    now_iso = _now_iso()
    fb_entry = {
        "ts": now_iso,
        "date": date_str,
        "sessionId": session_id,
        "exId": ex_id,
        "exName": ex_name,
        "setId": set_id,
        "setKey": set_key,
        "setLabel": set_label,
        "decision": decision,
        "cleanHit": clean_hit,
        "autoStatus": auto_status,
        "autoMethod": auto_method,
        "autoStartMs": auto_start_ms,
        "autoEndMs": auto_end_ms,
        "approvedStartMs": approved_start_ms,
        "approvedEndMs": approved_end_ms,
        "trimDeltaStartSec": d_s,
        "trimDeltaEndSec": d_e,
        "loggedReps": logged_reps,
        "autoReps": auto_reps,
        "gtReps": gt_reps,
        "reasons": clean_rs,
        "note": clean_note,
        "primaryCamera": primary_camera,
        "cameras": list(cameras),
        "fileName": file_name,
    }

    with _state_file_lock(root):
        fb_p = feedback_log_path(root)
        fb_p.parent.mkdir(parents=True, exist_ok=True)
        with fb_p.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(fb_entry) + "\n")

        st = load_trust_state(root)
        if decision == "approve":
            st["totalApproved"] += 1
        elif decision == "reject":
            st["totalRejected"] += 1
        elif decision == "criticize":
            st["totalCriticized"] += 1

        if clean_hit:
            if decision in ("approve", "confirm_auto"):
                st["totalCleanApproved"] += 1
            st["cleanStreak"] += 1
            if st["mode"] == "review" and st["cleanStreak"] >= st["autoThreshold"]:
                st["mode"] = "auto"
                st["autoGraduatedAt"] = now_iso
        else:
            st["cleanStreak"] = 0
            why_parts = [decision]
            if abs(d_s) > 1.0 or abs(d_e) > 1.0:
                why_parts.append(f"trim({d_s:+.1f}s,{d_e:+.1f}s)")
            if clean_rs:
                why_parts.extend(clean_rs)
            if clean_note:
                why_parts.append(clean_note[:60])
            st["lastResetReason"] = f"{ex_name} {set_label}: {' · '.join(why_parts)}"
            if st["mode"] == "auto":
                st["mode"] = "review"

        hist = list(st.get("history") or [])
        hist.append({
            "ts": now_iso,
            "date": date_str,
            "setKey": set_key,
            "exName": ex_name,
            "setLabel": set_label,
            "decision": decision,
            "cleanHit": clean_hit,
            "reasons": clean_rs,
            "note": clean_note,
        })
        st["history"] = hist[-40:]
        save_trust_state(root, st)
        return clean_hit, st


def _load_pending_doc(root: Path) -> dict[str, Any]:
    raw = _read_json(pending_attach_path(root), None)
    if not isinstance(raw, dict):
        return {"items": [], "unattach": []}
    return {
        "items": list(raw.get("items") or []),
        "unattach": list(raw.get("unattach") or []),
    }


def enqueue_phone_attachments(root: Path, entries: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    if not entries:
        return []
    with _state_file_lock(root):
        doc = _load_pending_doc(root)
        by_id: dict[str, dict[str, Any]] = {}
        order: list[str] = []
        for it in doc["items"]:
            vid = str(it.get("id") or "").strip()
            if vid:
                by_id[vid] = it
                order.append(vid)
        now_ms = int(time.time() * 1000)
        added: list[dict[str, Any]] = []
        for raw_e in entries:
            e = dict(raw_e)
            vid = str(e.get("id") or "").strip()
            if not vid:
                continue
            e["status"] = "pending"
            e.setdefault("createdAtMs", now_ms)
            e.pop("ackedAtMs", None)
            if vid not in by_id:
                order.append(vid)
            by_id[vid] = e
            added.append(e)
        doc["items"] = [by_id[k] for k in order][-250:]
        _atomic_write_json(pending_attach_path(root), doc)
        return added


def enqueue_phone_unattach(
    root: Path,
    *,
    session_id: str,
    set_id: str,
    video_items: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    with _state_file_lock(root):
        doc = _load_pending_doc(root)
        unattach = list(doc["unattach"])
        existing_ids = {str(u.get("videoId") or "") for u in unattach if u.get("status") == "pending"}
        now_ms = int(time.time() * 1000)
        new_rows: list[dict[str, Any]] = []
        for v in video_items:
            vid = str(v.get("id") or "").strip()
            if not vid or vid in existing_ids:
                continue
            row = {
                "id": f"un_{vid}_{now_ms}",
                "sessionId": session_id,
                "setId": set_id,
                "videoId": vid,
                "fileName": str(v.get("fileName") or ""),
                "status": "pending",
                "createdAtMs": now_ms,
            }
            unattach.append(row)
            new_rows.append(row)
        doc["unattach"] = unattach[-250:]
        # Also cancel any still-pending enqueue for the same videoId
        cancel_vids = {str(r["videoId"]) for r in new_rows}
        if cancel_vids:
            doc["items"] = [it for it in doc["items"] if not (it.get("status") == "pending" and str(it.get("id") or "") in cancel_vids)]
        _atomic_write_json(pending_attach_path(root), doc)
        return new_rows


def _load_drive_urls_by_filename(clips_root: Path | None) -> dict[str, str]:
    if clips_root is None:
        return {}
    idx_p = Path(clips_root) / "index.jsonl"
    if not idx_p.is_file():
        return {}
    out: dict[str, str] = {}
    for line in idx_p.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except Exception:
            continue
        fn = str(row.get("fileName") or "").strip()
        durl = str(row.get("driveUrl") or "").strip()
        if fn and durl:
            out[fn] = durl
    return out


def list_pending_phone_attachments(root: Path, *, clips_root: Path | None = None) -> dict[str, Any]:
    with _state_file_lock(root):
        doc = _load_pending_doc(root)
        drive_map = _load_drive_urls_by_filename(clips_root or (Path(root) / "clips"))
        atts = []
        for it in doc["items"]:
            if it.get("status") != "pending":
                continue
            copy_it = dict(it)
            fn = str(copy_it.get("fileName") or "")
            if fn and not copy_it.get("uri") and drive_map.get(fn):
                copy_it["uri"] = drive_map[fn]
            atts.append(copy_it)
        unatts = [dict(u) for u in doc["unattach"] if u.get("status") == "pending"]
        return {"attachments": atts, "unattach": unatts}


def ack_phone_attachments(
    root: Path,
    *,
    ids: Sequence[str] = (),
    unattach_ids: Sequence[str] = (),
) -> dict[str, Any]:
    id_set = {str(x).strip() for x in ids if str(x).strip()}
    un_set = {str(x).strip() for x in unattach_ids if str(x).strip()}
    now_ms = int(time.time() * 1000)
    with _state_file_lock(root):
        doc = _load_pending_doc(root)
        acked_att = 0
        acked_un = 0
        for it in doc["items"]:
            if str(it.get("id") or "") in id_set and it.get("status") != "acked":
                it["status"] = "acked"
                it["ackedAtMs"] = now_ms
                acked_att += 1
        for u in doc["unattach"]:
            if (str(u.get("id") or "") in un_set or str(u.get("videoId") or "") in un_set) and u.get("status") != "acked":
                u["status"] = "acked"
                u["ackedAtMs"] = now_ms
                acked_un += 1
        _atomic_write_json(pending_attach_path(root), doc)
        return {"ok": True, "ackedAttachments": acked_att, "ackedUnattach": acked_un}


def build_jpeg_thumb_b64(video_path: Path, width: int = 200) -> str:
    if not video_path.is_file():
        return ""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return ""
    try:
        nframes = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        idx = max(0, min(max(0, nframes - 1), int(round(nframes * 0.35))))
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, frame = cap.read()
        if not ok or frame is None:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = cap.read()
        if not ok or frame is None:
            return ""
        h, w = frame.shape[:2]
        if w > width > 0:
            nh = max(2, int(round(h * (width / float(w)))))
            frame = cv2.resize(frame, (int(width), nh), interpolation=cv2.INTER_AREA)
        ok_jpg, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 76])
        if not ok_jpg:
            return ""
        return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")
    finally:
        cap.release()


def build_attach_entries(
    clips: Sequence[dict[str, Any]],
    *,
    clips_root: Path,
    session_id: str,
    ex_id: str,
    set_id: str,
    lan_base: str = DEFAULT_LAN_BASE,
    source: str = "manual_approved",
    backfill_id: str = "",
) -> list[dict[str, Any]]:
    base = lan_base.rstrip("/")
    out: list[dict[str, Any]] = []
    for c in clips:
        fn = str(c.get("fileName") or "").strip()
        if not fn:
            continue
        cam_name = str(c.get("camera") or sc.get_default_camera()).strip()
        cam_slug = re.sub(r"[^a-z0-9]+", "_", cam_name.lower()).strip("_") or "cam"
        rel_lan = str(c.get("lanUrl") or "").strip()
        if not rel_lan:
            rel_lan = f"/clips/{fn}"
        full_lan = rel_lan if rel_lan.startswith("http") else f"{base}{rel_lan if rel_lan.startswith('/') else '/' + rel_lan}"
        mp4_path = _resolve_mp4_from_lan(clips_root, rel_lan, fn)
        thumb = build_jpeg_thumb_b64(mp4_path, width=200) if mp4_path else ""
        entry: dict[str, Any] = {
            "id": f"vid_{set_id}_{cam_slug}",
            "sessionId": session_id,
            "exId": ex_id,
            "setId": set_id,
            "camera": cam_name,
            "fileName": fn,
            "lanUrl": full_lan,
            "durationSec": int(round(float(c.get("durationSec") or 0))),
            "bytes": int(c.get("bytes") or (mp4_path.stat().st_size if mp4_path and mp4_path.is_file() else 0)),
            "clipStartMs": int(c.get("startMs") or 0),
            "clipEndMs": int(c.get("endMs") or 0),
            "hasAudio": bool(c.get("hasAudio", True)),
            "ms": int(c.get("createdAtMs") or int(time.time() * 1000)),
            "thumb": thumb,
            "source": source,
            "backfillId": backfill_id,
        }
        if c.get("driveUrl"):
            entry["uri"] = str(c["driveUrl"])
        out.append(entry)
    return out


def _resolve_mp4_from_lan(clips_root: Path, lan_url: str, file_name: str) -> Path | None:
    if "/clips/" in lan_url:
        tail = lan_url.split("/clips/", 1)[1].lstrip("/\\")
        cand = Path(clips_root) / tail
        if cand.is_file():
            return cand
    if file_name:
        for p in Path(clips_root).rglob(Path(file_name).name):
            if p.is_file():
                return p
    return None


def _audit_paths(root: Path, slug: str) -> tuple[Path, Path]:
    audits_dir = Path(root) / "audits"
    return audits_dir / f"{slug}_clip_audit.json", audits_dir


def _find_set_row(report: dict[str, Any], set_key: str) -> dict[str, Any] | None:
    for row in report.get("sets") or []:
        if isinstance(row, dict) and str(row.get("setKey") or "") == set_key:
            return row
    return None


def approve_backfill_set(
    root: Path,
    service: Any,
    slug: str,
    set_key: str,
    *,
    trim_start_sec: float | None = None,
    trim_end_sec: float | None = None,
    verdicts: Sequence[str] = (),
    notes: str = "",
    ground_truth_reps: float | int | None = None,
    lan_base: str = DEFAULT_LAN_BASE,
) -> dict[str, Any]:
    audit_json, _audits_dir = _audit_paths(root, slug)
    if not audit_json.is_file():
        return {"ok": False, "error": f"Clip audit {slug} not found", "status": 404}

    with _state_file_lock(root):
        report = _read_json(audit_json, None)
        if not isinstance(report, dict):
            return {"ok": False, "error": "Invalid audit JSON", "status": 500}
        row = _find_set_row(report, set_key)
        if row is None or not isinstance(row.get("backfill"), dict):
            return {"ok": False, "error": f"Staged backfill not found for {set_key}", "status": 404}
        bf = row["backfill"]
        if bf.get("state") in ("approved", "auto_applied"):
            return {"ok": True, "alreadyApplied": True, "state": bf.get("state"), "trust": load_trust_state(root)}

        orig_start_ms = int(bf.get("autoStartMs") or row.get("clipStartMs") or 0)
        orig_end_ms = int(bf.get("autoEndMs") or row.get("clipEndMs") or 0)
        cand_dur = max(1.0, (orig_end_ms - orig_start_ms) / 1000.0) if orig_end_ms > orig_start_ms else float(row.get("clipDurSec") or 10.0)

        t_in = 0.0 if trim_start_sec is None else max(0.0, float(trim_start_sec))
        t_out = cand_dur if trim_end_sec is None else min(cand_dur + 30.0, max(t_in + 1.0, float(trim_end_sec)))
        delta_s = t_in
        delta_e = t_out - cand_dur
        final_start_ms = orig_start_ms + int(round(delta_s * 1000.0))
        final_end_ms = orig_start_ms + int(round(t_out * 1000.0))
        if final_end_ms <= final_start_ms + 1000:
            final_end_ms = final_start_ms + 2000

        cams = [str(c).strip() for c in (bf.get("cameras") or [row.get("camera") or sc.get_default_camera()]) if str(c).strip()]
        sess_id = str(row.get("sessionId") or "")
        ex_name = str(row.get("exName") or "Lift")
        ex_id = str(row.get("exId") or "")
        set_id = str(row.get("setId") or "")

        clips = service.cut_clips_multi(
            session_id=sess_id,
            ex_name=ex_name,
            start_ms=final_start_ms,
            end_ms=final_end_ms,
            cameras=cams,
            include_audio=True,
            extra_meta={"autoClip": True, "backfillApproved": True, "setId": set_id, "exId": ex_id},
        )
        if not clips:
            return {"ok": False, "error": "Failed to cut multi-angle backfill clips from tape", "status": 500}

        bf_id = f"bf_{slug}_{set_id}"
        attach_entries = build_attach_entries(
            clips,
            clips_root=Path(service.clips_root),
            session_id=sess_id,
            ex_id=ex_id,
            set_id=set_id,
            lan_base=lan_base,
            source="manual_approved",
            backfill_id=bf_id,
        )
        enqueue_phone_attachments(root, attach_entries)
        if attach_entries:
            if hasattr(service, "notify_pending_attach"):
                service.notify_pending_attach(len(attach_entries))
            else:
                voice_svc = getattr(service, "voice", None)
                if voice_svc is not None and hasattr(voice_svc, "notify_pending_attach"):
                    voice_svc.notify_pending_attach(len(attach_entries))

        clean_hit, trust = record_backfill_decision(
            root,
            decision="approve",
            date_str=str(report.get("date") or slug[:10]),
            session_id=sess_id,
            ex_id=ex_id,
            ex_name=ex_name,
            set_id=set_id,
            set_key=set_key,
            set_label=str(row.get("setLabel") or ""),
            auto_status=str(row.get("status") or ""),
            auto_method=str(bf.get("method") or ""),
            auto_start_ms=orig_start_ms,
            auto_end_ms=orig_end_ms,
            approved_start_ms=final_start_ms,
            approved_end_ms=final_end_ms,
            trim_delta_start_sec=delta_s,
            trim_delta_end_sec=delta_e,
            logged_reps=row.get("loggedReps"),
            auto_reps=row.get("repsDetected"),
            gt_reps=ground_truth_reps,
            reasons=verdicts,
            note=notes,
            primary_camera=(attach_entries[0]["camera"] if attach_entries else (cams[0] if cams else "")),
            cameras=[a["camera"] for a in attach_entries],
            file_name=(attach_entries[0]["fileName"] if attach_entries else ""),
        )

        # Clean up staged candidate file after promoting to clips/
        cand_rel = str(bf.get("candidateRelPath") or "").strip()
        if cand_rel:
            cand_p = Path(root) / "audits" / "backfill_candidates" / cand_rel
            cand_p.unlink(missing_ok=True)

        bf["state"] = "approved"
        bf["approvedAt"] = _now_iso()
        bf["cleanHit"] = clean_hit
        bf["approvedStartMs"] = final_start_ms
        bf["approvedEndMs"] = final_end_ms
        bf["appliedClips"] = [
            {
                "id": a["id"],
                "camera": a["camera"],
                "fileName": a["fileName"],
                "lanUrl": a["lanUrl"],
                "durationSec": a["durationSec"],
            }
            for a in attach_entries
        ]
        if attach_entries:
            row["fileName"] = attach_entries[0]["fileName"]
            row["lanUrl"] = f"/clips/{str(report.get('date') or slug[:10])}/{attach_entries[0]['fileName']}"
            row["clipSource"] = "backfill_approved"
            row["clipStartMs"] = final_start_ms
            row["clipEndMs"] = final_end_ms
            row["allCameras"] = [a["camera"] for a in attach_entries]

        _atomic_write_json(audit_json, report)
        if attach_entries:
            try:
                import pose_calibration as pc

                c0 = attach_entries[0]
                pc.promote_manual_trim_to_ground_truth(
                    root,
                    file_name=str(c0["fileName"]),
                    date_str=str(report.get("date") or slug[:10]),
                    ex_id=ex_id,
                    ex_name=ex_name,
                    camera=str(c0.get("camera") or ""),
                    logged_reps=row.get("loggedReps"),
                    trim_start_sec=0.0,
                    trim_end_sec=float(c0.get("durationSec") or 0.0),
                    ground_truth_reps=ground_truth_reps if ground_truth_reps is not None else row.get("loggedReps"),
                    source="backfill_approved",
                    verdicts=["backfill_approved", *(str(v) for v in verdicts if str(v).strip())],
                )
                if hasattr(service, "_schedule_pose_calibration_rebuild"):
                    service._schedule_pose_calibration_rebuild()
            except Exception:
                pass
        pending = list_pending_phone_attachments(root, clips_root=Path(service.clips_root))
        return {
            "ok": True,
            "state": "approved",
            "cleanHit": clean_hit,
            "trust": trust,
            "clips": attach_entries,
            "pendingCount": len(pending["attachments"]),
            "backfill": bf,
        }


def reject_backfill_set(
    root: Path,
    slug: str,
    set_key: str,
    *,
    reasons: Sequence[str] = (),
    notes: str = "",
) -> dict[str, Any]:
    audit_json, _audits_dir = _audit_paths(root, slug)
    if not audit_json.is_file():
        return {"ok": False, "error": f"Clip audit {slug} not found", "status": 404}

    with _state_file_lock(root):
        report = _read_json(audit_json, None)
        if not isinstance(report, dict):
            return {"ok": False, "error": "Invalid audit JSON", "status": 500}
        row = _find_set_row(report, set_key)
        if row is None or not isinstance(row.get("backfill"), dict):
            return {"ok": False, "error": f"Staged backfill not found for {set_key}", "status": 404}
        bf = row["backfill"]

        cand_rel = str(bf.get("candidateRelPath") or "").strip()
        if cand_rel:
            cand_p = Path(root) / "audits" / "backfill_candidates" / cand_rel
            cand_p.unlink(missing_ok=True)

        clean_hit, trust = record_backfill_decision(
            root,
            decision="reject",
            date_str=str(report.get("date") or slug[:10]),
            session_id=str(row.get("sessionId") or ""),
            ex_id=str(row.get("exId") or ""),
            ex_name=str(row.get("exName") or ""),
            set_id=str(row.get("setId") or ""),
            set_key=set_key,
            set_label=str(row.get("setLabel") or ""),
            auto_status=str(row.get("status") or ""),
            auto_method=str(bf.get("method") or ""),
            auto_start_ms=bf.get("autoStartMs"),
            auto_end_ms=bf.get("autoEndMs"),
            logged_reps=row.get("loggedReps"),
            auto_reps=row.get("repsDetected"),
            reasons=reasons,
            note=notes,
            primary_camera=str(row.get("camera") or ""),
            cameras=list(bf.get("cameras") or []),
            file_name=str(row.get("fileName") or ""),
        )

        bf["state"] = "rejected"
        bf["rejectedAt"] = _now_iso()
        bf["rejectedReasons"] = _clean_reasons(reasons)
        bf["rejectedNote"] = str(notes or "").strip()
        bf["candidateRelPath"] = ""
        row["lanUrl"] = ""
        row["fileName"] = ""
        _atomic_write_json(audit_json, report)
        return {"ok": True, "state": "rejected", "cleanHit": clean_hit, "trust": trust, "backfill": bf}


def criticize_backfill_set(
    root: Path,
    service: Any,
    slug: str,
    set_key: str,
    *,
    reasons: Sequence[str] = (),
    notes: str = "",
    undo_attach: bool = True,
    confirm_clean: bool = False,
) -> dict[str, Any]:
    audit_json, _audits_dir = _audit_paths(root, slug)
    if not audit_json.is_file():
        return {"ok": False, "error": f"Clip audit {slug} not found", "status": 404}

    with _state_file_lock(root):
        report = _read_json(audit_json, None)
        if not isinstance(report, dict):
            return {"ok": False, "error": "Invalid audit JSON", "status": 500}
        row = _find_set_row(report, set_key)
        if row is None or not isinstance(row.get("backfill"), dict):
            return {"ok": False, "error": f"Backfill record not found for {set_key}", "status": 404}
        bf = row["backfill"]
        sess_id = str(row.get("sessionId") or "")
        set_id = str(row.get("setId") or "")
        applied = list(bf.get("appliedClips") or [])

        if confirm_clean:
            clean_hit, trust = record_backfill_decision(
                root,
                decision="confirm_auto",
                date_str=str(report.get("date") or slug[:10]),
                session_id=sess_id,
                ex_id=str(row.get("exId") or ""),
                ex_name=str(row.get("exName") or ""),
                set_id=set_id,
                set_key=set_key,
                set_label=str(row.get("setLabel") or ""),
                auto_status=str(row.get("status") or ""),
                auto_method=str(bf.get("method") or ""),
                auto_start_ms=bf.get("autoStartMs"),
                auto_end_ms=bf.get("autoEndMs"),
                approved_start_ms=bf.get("autoStartMs"),
                approved_end_ms=bf.get("autoEndMs"),
                logged_reps=row.get("loggedReps"),
                auto_reps=row.get("repsDetected"),
                primary_camera=str(row.get("camera") or ""),
                cameras=list(bf.get("cameras") or []),
                file_name=str(row.get("fileName") or ""),
            )
            bf["confirmedClean"] = True
            bf["confirmedAt"] = _now_iso()
            _atomic_write_json(audit_json, report)
            fn_c = str(row.get("fileName") or "").strip()
            if fn_c:
                try:
                    import pose_calibration as pc

                    pc.promote_manual_trim_to_ground_truth(
                        root,
                        file_name=fn_c,
                        date_str=str(report.get("date") or slug[:10]),
                        ex_id=str(row.get("exId") or ""),
                        ex_name=str(row.get("exName") or ""),
                        camera=str(row.get("camera") or ""),
                        logged_reps=row.get("loggedReps"),
                        ground_truth_reps=row.get("loggedReps"),
                        source="backfill_approved",
                        verdicts=["backfill_approved", "confirmed_clean"],
                    )
                    if hasattr(service, "_schedule_pose_calibration_rebuild"):
                        service._schedule_pose_calibration_rebuild()
                except Exception:
                    pass
            return {"ok": True, "state": bf.get("state"), "cleanHit": clean_hit, "trust": trust, "backfill": bf}

        clean_hit, trust = record_backfill_decision(
            root,
            decision="criticize",
            date_str=str(report.get("date") or slug[:10]),
            session_id=sess_id,
            ex_id=str(row.get("exId") or ""),
            ex_name=str(row.get("exName") or ""),
            set_id=set_id,
            set_key=set_key,
            set_label=str(row.get("setLabel") or ""),
            auto_status=str(row.get("status") or ""),
            auto_method=str(bf.get("method") or ""),
            auto_start_ms=bf.get("autoStartMs"),
            auto_end_ms=bf.get("autoEndMs"),
            logged_reps=row.get("loggedReps"),
            auto_reps=row.get("repsDetected"),
            reasons=reasons,
            note=notes,
            primary_camera=str(row.get("camera") or ""),
            cameras=list(bf.get("cameras") or []),
            file_name=str(row.get("fileName") or ""),
        )

        unattach_rows: list[dict[str, Any]] = []
        removed_fns: set[str] = set()
        if str(row.get("fileName") or "").strip():
            removed_fns.add(str(row.get("fileName") or "").strip())
        for ac in applied:
            fn_a = str(ac.get("fileName") or "").strip()
            if fn_a:
                removed_fns.add(fn_a)
        if removed_fns:
            try:
                import pose_calibration as pc

                removed_gt = 0
                for fn_drop in removed_fns:
                    removed_gt += pc.remove_auto_ground_truth_for_file(root, fn_drop)
                if removed_gt > 0 and hasattr(service, "_schedule_pose_calibration_rebuild"):
                    service._schedule_pose_calibration_rebuild()
            except Exception:
                pass
        if undo_attach and applied:
            for ac in applied:
                try:
                    service.delete_clip(lan_url=str(ac.get("lanUrl") or ""), file_name=str(ac.get("fileName") or ""))
                except Exception:
                    pass
            unattach_rows = enqueue_phone_unattach(root, session_id=sess_id, set_id=set_id, video_items=applied)
            bf["state"] = "undone"
            bf["undoneAt"] = _now_iso()
            row["lanUrl"] = ""
            row["fileName"] = ""
        else:
            bf["criticized"] = True
            bf["criticizedAt"] = _now_iso()
        bf["criticizedReasons"] = _clean_reasons(reasons)
        bf["criticizedNote"] = str(notes or "").strip()
        _atomic_write_json(audit_json, report)
        return {
            "ok": True,
            "state": bf.get("state"),
            "cleanHit": clean_hit,
            "trust": trust,
            "unattachQueued": len(unattach_rows),
            "backfill": bf,
        }


def register_backfill_routes(
    app: Any,
    service: Any,
    serve_mp4_fn: Callable[[Path, str], Response],
) -> None:
    """Attach Option A/B staged backfill, trust-ladder, and Pixel pending-attach routes."""

    @app.get("/api/clips/backfill/trust")
    def api_clips_backfill_trust() -> Response:
        root = Path(service.root)
        st = load_trust_state(root)
        pend = list_pending_phone_attachments(root, clips_root=Path(service.clips_root))
        resp = jsonify({
            "ok": True,
            "trust": st,
            "pendingAttachCount": len(pend["attachments"]),
            "pendingUnattachCount": len(pend["unattach"]),
        })
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/clips/backfill/mode")
    def api_clips_backfill_mode() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Expected JSON body"}), 400
        mode = body.get("mode")
        if mode is not None and mode not in ("review", "auto"):
            return jsonify({"ok": False, "error": "Invalid mode (expected 'review' or 'auto')"}), 400
        st = set_trust_mode(
            Path(service.root),
            mode=mode,
            reset_streak=bool(body.get("resetStreak", False)),
            reason=str(body.get("reason") or ""),
        )
        return jsonify({"ok": True, "trust": st})

    @app.get("/api/clips/audits/backfill-clip/<path:relpath>")
    def api_clips_audit_backfill_clip(relpath: str) -> Response:
        clean = relpath.strip("/\\")
        if not clean:
            return Response(status=400)
        return serve_mp4_fn(Path(service.root) / "audits" / "backfill_candidates", clean)

    @app.post("/api/clips/audits/<slug>/backfill/approve")
    def api_clips_backfill_approve(slug: str) -> Response:
        clean_slug = str(slug or "").strip()
        if not _SLUG_RE.match(clean_slug):
            return jsonify({"ok": False, "error": "Invalid audit slug"}), 400
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict) or not str(body.get("setKey") or "").strip():
            return jsonify({"ok": False, "error": "Missing setKey"}), 400
        trim_s = float(body["trimStartSec"]) if body.get("trimStartSec") is not None else None
        trim_e = float(body["trimEndSec"]) if body.get("trimEndSec") is not None else None
        res = approve_backfill_set(
            Path(service.root),
            service,
            clean_slug,
            str(body["setKey"]).strip(),
            trim_start_sec=trim_s,
            trim_end_sec=trim_e,
            verdicts=body.get("verdicts") or (),
            notes=str(body.get("notes") or ""),
            ground_truth_reps=body.get("groundTruthReps"),
        )
        status = int(res.pop("status", 200))
        return jsonify(res), status

    @app.post("/api/clips/audits/<slug>/backfill/reject")
    def api_clips_backfill_reject(slug: str) -> Response:
        clean_slug = str(slug or "").strip()
        if not _SLUG_RE.match(clean_slug):
            return jsonify({"ok": False, "error": "Invalid audit slug"}), 400
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict) or not str(body.get("setKey") or "").strip():
            return jsonify({"ok": False, "error": "Missing setKey"}), 400
        res = reject_backfill_set(
            Path(service.root),
            clean_slug,
            str(body["setKey"]).strip(),
            reasons=body.get("reasons") or body.get("verdicts") or (),
            notes=str(body.get("notes") or ""),
        )
        status = int(res.pop("status", 200))
        return jsonify(res), status

    @app.post("/api/clips/audits/<slug>/backfill/criticize")
    def api_clips_backfill_criticize(slug: str) -> Response:
        clean_slug = str(slug or "").strip()
        if not _SLUG_RE.match(clean_slug):
            return jsonify({"ok": False, "error": "Invalid audit slug"}), 400
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict) or not str(body.get("setKey") or "").strip():
            return jsonify({"ok": False, "error": "Missing setKey"}), 400
        res = criticize_backfill_set(
            Path(service.root),
            service,
            clean_slug,
            str(body["setKey"]).strip(),
            reasons=body.get("reasons") or body.get("verdicts") or (),
            notes=str(body.get("notes") or ""),
            undo_attach=bool(body.get("undoAttach", True)),
            confirm_clean=bool(body.get("confirmClean", False)),
        )
        status = int(res.pop("status", 200))
        return jsonify(res), status

    @app.get("/api/clips/pending-attach")
    def api_clips_pending_attach() -> Response:
        pend = list_pending_phone_attachments(Path(service.root), clips_root=Path(service.clips_root))
        resp = jsonify({"ok": True, **pend})
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/clips/pending-attach/ack")
    def api_clips_pending_attach_ack() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Expected JSON body"}), 400
        res = ack_phone_attachments(
            Path(service.root),
            ids=body.get("ids") or (),
            unattach_ids=body.get("unattachIds") or (),
        )
        return jsonify(res)
