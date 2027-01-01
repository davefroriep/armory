"""Hybrid $0 Local 8 Hz GPU Pose Rep Verifier, 5 fps Gemini Flash Disagreement Tiebreaker,
and Idempotent Promotion of Approved Legacy Clips into `S:\\ArmoryCam\\clips\\` + Google Drive.
"""

from __future__ import annotations

import concurrent.futures
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np

try:
    from . import gemini_video_referee as gvr
    from . import legacy_pipeline as lp
    from . import legacy_takeout_pull as ltp
    from . import lift_detector as ld
    from . import pose_backends as pb
except ImportError:
    import gemini_video_referee as gvr  # type: ignore
    import legacy_pipeline as lp  # type: ignore
    import legacy_takeout_pull as ltp  # type: ignore
    import lift_detector as ld  # type: ignore
    import pose_backends as pb  # type: ignore

DEFAULT_ARMORY_CLIPS_ROOT = Path(r"S:\ArmoryCam\clips")
DEFAULT_DRIVE_CLIPS_ROOT = Path(r"J:\My Drive\Backups\ArmoryFit Backup\Clips")
DEFAULT_DRIVE_META_ROOT = Path(r"J:\My Drive\Backups\ArmoryFit Backup\Legacy_Meta")


# ---------------------------------------------------------------------------
# 1. $0 Local 8 Hz GPU Pose Rep Counter (supports 0, 1, 2 .. 40+ reps)
# ---------------------------------------------------------------------------

def zigzag_extrema_1d(
    s: np.ndarray,
    t: np.ndarray,
    min_prom: float,
    min_half_sec: float = 0.22,
) -> list[tuple[float, float]]:
    """Self-contained alternating (time, value) peak/trough extractor with trailing flush."""
    if len(s) < 3:
        return []
    ext: list[tuple[float, float, int]] = []
    cur_min = float(s[0])
    cur_min_t = float(t[0])
    cur_max = float(s[0])
    cur_max_t = float(t[0])
    direction = 0
    for i in range(1, len(s)):
        v = float(s[i])
        ti = float(t[i])
        if direction == 0:
            if v < cur_min:
                cur_min, cur_min_t = v, ti
            if v > cur_max:
                cur_max, cur_max_t = v, ti
            if cur_max - cur_min >= min_prom:
                if cur_max_t > cur_min_t:
                    ext.append((cur_min_t, cur_min, -1))
                    direction = 1
                else:
                    ext.append((cur_max_t, cur_max, 1))
                    direction = -1
        elif direction == 1:
            if v > cur_max:
                cur_max, cur_max_t = v, ti
            elif cur_max - v >= min_prom and (cur_max_t - ext[-1][0]) >= min_half_sec:
                ext.append((cur_max_t, cur_max, 1))
                cur_min, cur_min_t = v, ti
                direction = -1
        else:
            if v < cur_min:
                cur_min, cur_min_t = v, ti
            elif v - cur_min >= min_prom and (cur_min_t - ext[-1][0]) >= min_half_sec:
                ext.append((cur_min_t, cur_min, -1))
                cur_max, cur_max_t = v, ti
                direction = 1
    if ext:
        if direction == 1 and (cur_max - ext[-1][1]) >= min_prom and (cur_max_t - ext[-1][0]) >= min_half_sec:
            ext.append((cur_max_t, cur_max, 1))
        elif direction == -1 and (ext[-1][1] - cur_min) >= min_prom and (cur_min_t - ext[-1][0]) >= min_half_sec:
            ext.append((cur_min_t, cur_min, -1))
    return [(x[0], x[1]) for x in ext]


def count_reps_1d(vals: np.ndarray, times: np.ndarray, min_half_sec: float = 0.24) -> int:
    """Count full oscillation cycles in a smoothed 1D kinematic signal using adaptive prominence."""
    if len(vals) < 5:
        return 0
    k = np.array([1.0, 4.0, 6.0, 4.0, 1.0]) / 16.0
    pad = np.pad(vals, (2, 2), mode="edge")
    s = np.convolve(pad, k, mode="valid")

    span = float(np.percentile(s, 95) - np.percentile(s, 5))
    if span < 0.035:
        return 0
    prom0 = max(0.028, 0.26 * span)
    ext = zigzag_extrema_1d(s, times, min_prom=prom0, min_half_sec=min_half_sec)
    if len(ext) < 3:
        return 0
    amps = [abs(ext[i + 1][1] - ext[i][1]) for i in range(len(ext) - 1)]
    med_amp = float(np.median(amps))
    prom1 = max(0.028, 0.36 * med_amp)
    ext2 = zigzag_extrema_1d(s, times, min_prom=prom1, min_half_sec=min_half_sec)
    if len(ext2) < 3:
        return 0
    amps2 = [abs(ext2[i + 1][1] - ext2[i][1]) for i in range(len(ext2) - 1)]
    good_half = sum(1 for a in amps2 if a >= 0.36 * med_amp)
    return int(good_half // 2)


def sample_video_frames(path: Path, sample_hz: float = 8.0) -> tuple[list[tuple[float, np.ndarray]], float]:
    cap = cv2.VideoCapture(str(path))
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
    if fps <= 1.0 or fps > 240.0:
        fps = 30.0
    n_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    dur = n_frames / fps if n_frames > 0 else 0.0
    step = max(1, int(round(fps / sample_hz)))
    out: list[tuple[float, np.ndarray]] = []
    idx = 0
    while True:
        if idx % step == 0:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            out.append((idx / fps, frame))
        else:
            if not cap.grab():
                break
        idx += 1
    cap.release()
    if out and dur <= 0:
        dur = out[-1][0]
    return out, dur


def compute_local_pose_reps_for_clip(clip: dict[str, Any], root: Path = ltp.DEFAULT_LEGACY_ROOT) -> dict[str, Any]:
    t_rel = clip.get("trimmed_rel")
    src = (root / str(t_rel)) if t_rel else Path(str(clip.get("trimmed_path") or clip.get("raw_path") or ""))
    if not src.exists():
        raw_p = Path(str(clip.get("raw_path") or ""))
        if raw_p.exists():
            src = raw_p
        else:
            return {"ok": False, "error": "video_missing"}

    ex = str(clip.get("final_ex_id") or clip.get("ex_id") or "").lower()
    frames_t, dur = sample_video_frames(src, sample_hz=8.0)
    if len(frames_t) < 5:
        return {"ok": True, "cv_reps": 0, "cv_rep_channels": "short", "dur": round(dur, 2)}

    pframes = ld.extract_pose_frames(frames_t, imgsz=480, batch_size=32, use_one_euro=True)
    if len(pframes) < 5:
        return {"ok": True, "cv_reps": 0, "cv_rep_channels": "no_person", "dur": round(dur, 2)}

    times = np.array([pf.t for pf in pframes], dtype=np.float64)

    def _arr(attr: str) -> np.ndarray:
        vals = [getattr(pf, attr, None) for pf in pframes]
        out = np.zeros(len(vals), dtype=np.float64)
        last = 0.5
        for i, v in enumerate(vals):
            if v is not None and np.isfinite(v):
                last = float(v)
            out[i] = last
        return out

    is_upper = (
        any(w in ex for w in ("bench", "press", "fly", "triceps", "pushdown", "curl", "pulldown", "pull-up", "chin-up", "dip", "lateral-raise", "face-pull"))
        and "squat" not in ex
        and "leg-press" not in ex
    )
    is_hinge_row = any(w in ex for w in ("deadlift", "row", "back-extension", "glute-ham", "hip-thrust"))

    if is_upper:
        wy = _arr("wrist_y")
        ea = _arr("elbow_ang") / 180.0
        c_w = count_reps_1d(wy, times, min_half_sec=0.22)
        c_e = count_reps_1d(ea, times, min_half_sec=0.22)
        # Prefer wrist when non-zero and elbow shows noisy micro-oscillation (>2.5x wrist on short clips)
        if dur <= 12.0 and c_w in (1, 2) and c_e >= c_w + 3:
            cnt = c_w
        else:
            cnt = max(c_w, c_e)
        ch = f"wrist={c_w},elbow={c_e}"
    elif is_hinge_row:
        sy = _arr("sh_y")
        hy = _arr("hip_y")
        c_s = count_reps_1d(sy, times, min_half_sec=0.32)
        c_h = count_reps_1d(hy, times, min_half_sec=0.32)
        cnt = c_s if c_s > 0 else c_h
        ch = f"sh={c_s},hip={c_h}"
    else:
        hy = _arr("hip_y")
        sy = _arr("sh_y")
        ka = _arr("knee_ang") / 180.0
        c_h = count_reps_1d(hy, times, min_half_sec=0.26)
        c_s = count_reps_1d(sy, times, min_half_sec=0.26)
        c_k = count_reps_1d(ka, times, min_half_sec=0.26)
        cnt = int(round(float(np.median([c_h, c_s, c_k]))))
        ch = f"hip={c_h},sh={c_s},knee={c_k}"

    return {"ok": True, "cv_reps": int(cnt), "cv_rep_channels": ch, "dur": round(dur, 2)}


def _is_weight_locked(clip: dict[str, Any]) -> bool:
    if clip.get("weight_locked") is True or clip.get("weight_unknown") is True:
        return True
    return clip.get("weight_locked") is not False and clip.get("review_status") == "approved"


def _is_reps_locked(clip: dict[str, Any]) -> bool:
    if clip.get("reps_locked") is True:
        return True
    return clip.get("reps_locked") is not False and clip.get("review_status") == "approved"


def verify_legacy_reps_local(
    root: Path = ltp.DEFAULT_LEGACY_ROOT,
    *,
    force: bool = False,
    progress_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Run $0 8 Hz CUDA pose rep counter across unlocked lifts; auto-lock when matching Stage 2."""
    doc = ltp.load_manifest(root)
    todo: list[tuple[str, dict[str, Any]]] = []
    already_locked = 0
    for cid, c in sorted(doc["clips"].items(), key=lambda kv: kv[1].get("captured_ms") or 0):
        if c.get("is_lift") is not True or c.get("review_status") == "non_lift":
            continue
        if _is_reps_locked(c) and not force:
            already_locked += 1
            continue
        if not force and c.get("cv_reps") is not None and c.get("rep_verify_source"):
            continue
        todo.append((cid, dict(c)))

    agreed = 0
    disagreed = 0
    errors = 0
    promoted_golden = 0
    pending_patches: dict[str, dict[str, Any]] = {}
    t0 = time.time()

    def _commit_batch(patches: dict[str, dict[str, Any]]) -> None:
        nonlocal promoted_golden
        if not patches:
            return

        def _mut(disk_doc: dict[str, Any]) -> int:
            g = 0
            for k, p in patches.items():
                cur = disk_doc.get("clips", {}).get(k)
                if not cur:
                    continue
                # Never overwrite a clip whose reps were manually locked while batch was running
                if _is_reps_locked(cur) and not force:
                    continue
                cur.update(p)
                if cur.get("reps_locked") is True and _is_weight_locked(cur) and cur.get("review_status") != "approved":
                    cur["review_status"] = "approved"
                    cur["reviewed_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                    g += 1
            return g

        promoted_golden += int(ltp.update_manifest_atomic(_mut, root) or 0)

    for idx, (cid, c) in enumerate(todo, 1):
        res = compute_local_pose_reps_for_clip(c, root)
        if not res.get("ok"):
            errors += 1
            continue
        cv_r = int(res["cv_reps"])
        s2_raw = c.get("estimated_reps")
        s2_r = int(round(float(s2_raw))) if s2_raw is not None else -1

        # Require >= 1 rep for 2-way auto-lock so 0-rep failed lifts still get 5fps failure verification
        if s2_r >= 1 and cv_r == s2_r:
            agreed += 1
            pending_patches[cid] = {
                "cv_reps": cv_r,
                "cv_rep_channels": res["cv_rep_channels"],
                "final_reps": float(cv_r),
                "reps_locked": True,
                "needs_rep_verify": False,
                "rep_verify_source": "s2_cv_agree",
            }
        else:
            disagreed += 1
            pending_patches[cid] = {
                "cv_reps": cv_r,
                "cv_rep_channels": res["cv_rep_channels"],
                "rep_verify_source": "pending_tiebreak",
            }

        if len(pending_patches) >= 20:
            _commit_batch(pending_patches)
            pending_patches.clear()

        if progress_cb and (idx == 1 or idx % 25 == 0 or idx == len(todo)):
            elapsed = time.time() - t0
            eta = (elapsed / idx) * (len(todo) - idx) if idx else 0.0
            progress_cb(
                f"[LocalPoseReps {idx}/{len(todo)}] agree_locked={agreed} need_tiebreak={disagreed} "
                f"err={errors} | elapsed={elapsed:.0f}s ETA={eta:.0f}s"
            )

    if pending_patches:
        _commit_batch(pending_patches)

    return {
        "already_locked": already_locked,
        "scanned": len(todo),
        "agreed_locked": agreed,
        "need_tiebreak": disagreed,
        "promoted_golden": promoted_golden,
        "errors": errors,
        "elapsed_sec": round(time.time() - t0, 1),
    }


# ---------------------------------------------------------------------------
# 2. 5 fps Gemini Flash Timestamp-Enumeration Disagreement Tiebreaker
# ---------------------------------------------------------------------------

TIEBREAK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "unilateral_mode": {"type": "string", "enum": ["bilateral", "single_side", "sequential_lr", "alternating"]},
        "lockout_timestamps_sec": {"type": "array", "items": {"type": "number"}},
        "completed_reps": {"type": "integer"},
        "had_failed_rep": {"type": "boolean"},
    },
    "required": ["unilateral_mode", "lockout_timestamps_sec", "completed_reps", "had_failed_rep"],
}

TIEBREAK_SYSTEM = """You are a strict strength referee counting ONLY completed repetitions in an already-trimmed lifting video.
- List the completion/lockout timestamp (in seconds) of EVERY completed rep in `lockout_timestamps_sec` from start to end of the clip.
- NEVER stop counting early on high-rep sets (15–35+ reps): log every single rep timestamp one by one.
- Do NOT count unracking, walkout, reracking, or failed attempts dumped onto safety pins / rescued by a spotter (`had_failed_rep=true`).
- If the lifter performs all reps on one arm/leg and then switches sides in the same clip, set `unilateral_mode="sequential_lr"` (or `"alternating"` if alternating L/R).
- Return strictly JSON."""


def resolve_rep_arbiter(
    s2_reps: int | None,
    cv_reps: int | None,
    tb_completed_reps: int,
    lockout_timestamps_sec: list[float],
    unilateral_mode: str = "bilateral",
) -> dict[str, Any]:
    """Deterministic 2-of-3 rep arbiter with high-rep timestamp-consistency rule and unilateral normalization."""
    raw_tb = max(0, int(tb_completed_reps))
    ts_len = len(lockout_timestamps_sec or [])
    ts_consistent = abs(ts_len - raw_tb) <= 1

    candidates_tb = [raw_tb]
    if unilateral_mode in ("sequential_lr", "alternating") and raw_tb >= 2 and raw_tb % 2 == 0:
        candidates_tb.append(raw_tb // 2)

    # 1. Exact 2-of-3 match with Stage 2 or Local 8Hz CV
    for cand in candidates_tb:
        if s2_reps is not None and cand == s2_reps and ts_consistent:
            return {"locked": True, "final_reps": float(cand), "source": "flash_5fps_s2_agree", "needs_verify": False}
        if cv_reps is not None and cand == cv_reps and ts_consistent:
            return {"locked": True, "final_reps": float(cand), "source": "flash_5fps_cv_agree", "needs_verify": False}

    # 2. High-rep AMRAP rule (>= 12 reps) where 1-fps Stage 2 under-aliased and 5-fps Flash enumerated 1:1 timestamps cleanly
    if raw_tb >= 12 and ts_len == raw_tb:
        eff = (raw_tb // 2) if (unilateral_mode in ("sequential_lr", "alternating") and raw_tb % 2 == 0 and s2_reps is not None and abs((raw_tb // 2) - s2_reps) < abs(raw_tb - s2_reps)) else raw_tb
        return {"locked": True, "final_reps": float(eff), "source": "flash_5fps_highrep_enum", "needs_verify": False}

    # 3. True 3-way split -> quarantine for 2-second human check instead of silently guessing
    return {"locked": False, "final_reps": None, "tiebreak_reps": raw_tb, "source": "three_way_split", "needs_verify": True}


def tiebreak_legacy_rep_disagreements(
    root: Path = ltp.DEFAULT_LEGACY_ROOT,
    *,
    workers: int = 4,
    max_usd: float = 1.50,
    progress_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Run 5 fps Gemini Flash timestamp tiebreaker ONLY on clips where Local 8Hz Pose != Stage 2."""
    from google.genai import types  # type: ignore

    doc = ltp.load_manifest(root)
    todo: list[tuple[str, dict[str, Any]]] = []
    for cid, c in sorted(doc["clips"].items(), key=lambda kv: kv[1].get("captured_ms") or 0):
        if c.get("is_lift") is not True or c.get("review_status") == "non_lift":
            continue
        if _is_reps_locked(c):
            continue
        if c.get("rep_verify_source") == "three_way_split":
            continue
        todo.append((cid, dict(c)))

    if not todo:
        return {"todo": 0, "locked": 0, "quarantined": 0, "errors": 0, "est_usd": 0.0}

    client = lp._make_genai_client(root=root.parent if root.name == "legacy" else root)
    ff = gvr.resolve_ffmpeg()
    spend_lock = threading.Lock()
    stop_event = threading.Event()
    spend = {"usd": 0.0}
    abort_msg: dict[str, str] = {}

    locked = 0
    quarantined = 0
    errors = 0
    promoted_golden = 0
    pending_patches: dict[str, dict[str, Any]] = {}
    t0 = time.time()

    def _commit_batch(patches: dict[str, dict[str, Any]]) -> None:
        nonlocal promoted_golden
        if not patches:
            return

        def _mut(disk_doc: dict[str, Any]) -> int:
            g = 0
            for k, p in patches.items():
                cur = disk_doc.get("clips", {}).get(k)
                if not cur or _is_reps_locked(cur):
                    continue
                cur.update(p)
                if cur.get("reps_locked") is True and _is_weight_locked(cur) and cur.get("review_status") != "approved":
                    cur["review_status"] = "approved"
                    cur["reviewed_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                    g += 1
            return g

        promoted_golden += int(ltp.update_manifest_atomic(_mut, root) or 0)

    with tempfile.TemporaryDirectory() as td:
        tmp_dir = Path(td)

        def _one(item: tuple[str, dict[str, Any]]) -> tuple[str, dict[str, Any]]:
            cid, c = item
            if stop_event.is_set():
                return cid, {"status": "aborted"}
            with spend_lock:
                if spend["usd"] >= max_usd:
                    abort_msg["msg"] = f"max_usd reached (${spend['usd']:.4f} >= ${max_usd:.2f})"
                    stop_event.set()
                    return cid, {"status": "aborted"}

            t_rel = c.get("trimmed_rel")
            src = (root / str(t_rel)) if t_rel else Path(str(c.get("trimmed_path") or c.get("raw_path") or ""))
            if not src.exists():
                return cid, {"status": "error", "error": "video_missing"}

            dur = float(c.get("trimmed_duration_sec") or c.get("duration_sec") or gvr.probe_duration(src) or 10.0)
            fps = 5.0 if dur <= 50.0 else 4.0
            out_mp4 = tmp_dir / f"{cid}.mp4"
            try:
                subprocess.run(
                    [
                        ff, "-y", "-hide_banner", "-loglevel", "error",
                        "-i", str(src),
                        "-an", "-r", str(fps),
                        "-vf", "scale=if(gt(iw\\,ih)\\,-2\\,480):if(gt(iw\\,ih)\\,480\\,-2)",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p",
                        str(out_mp4),
                    ],
                    check=True,
                    timeout=120,
                )
                mp4_bytes = out_mp4.read_bytes()
            except Exception as exc:
                return cid, {"status": "error", "error": f"ffmpeg: {exc}"[:160]}
            finally:
                out_mp4.unlink(missing_ok=True)

            ex_lbl = str(c.get("final_ex_id") or c.get("ex_id") or "lift")
            part = types.Part(
                inline_data=types.Blob(data=mp4_bytes, mime_type="video/mp4"),
                video_metadata=types.VideoMetadata(fps=fps),
            )
            cfg = types.GenerateContentConfig(
                system_instruction=TIEBREAK_SYSTEM,
                temperature=0.0,
                response_mime_type="application/json",
                response_schema=TIEBREAK_SCHEMA,
                media_resolution=types.MediaResolution.MEDIA_RESOLUTION_LOW,
                thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.MEDIUM),
            )
            try:
                resp = client.models.generate_content(
                    model="gemini-flash-latest",
                    contents=[
                        part,
                        f"Exercise: {ex_lbl} (duration {dur:.1f}s). Enumerate every completed rep lockout timestamp and exact completed_reps.",
                    ],
                    config=cfg,
                )
            except Exception as exc:
                if lp.is_spend_cap_error(exc):
                    abort_msg["msg"] = str(exc)[:180]
                    stop_event.set()
                return cid, {"status": "error", "error": str(exc)[:180]}

            usage = lp._extract_usage(resp)
            rec = lp.record_legacy_usage(root, stage="rep_tiebreak_5fps", model="gemini-flash-latest", clip_id=cid, usage=usage)
            with spend_lock:
                spend["usd"] += float(rec["est_usd"])

            try:
                d = json.loads((resp.text or "{}").strip())
            except Exception:
                return cid, {"status": "error", "error": "bad_json"}

            s2_raw = c.get("estimated_reps")
            s2_r = int(round(float(s2_raw))) if s2_raw is not None else None
            cv_raw = c.get("cv_reps")
            cv_r = int(round(float(cv_raw))) if cv_raw is not None else None
            arb = resolve_rep_arbiter(
                s2_reps=s2_r,
                cv_reps=cv_r,
                tb_completed_reps=int(d.get("completed_reps") or 0),
                lockout_timestamps_sec=list(d.get("lockout_timestamps_sec") or []),
                unilateral_mode=str(d.get("unilateral_mode") or "bilateral"),
            )
            patch: dict[str, Any] = {
                "tiebreak_reps": int(d.get("completed_reps") or 0),
                "had_failed_rep": bool(d.get("had_failed_rep")),
                "rep_verify_source": arb["source"],
                "needs_rep_verify": arb["needs_verify"],
            }
            if arb["locked"]:
                patch["final_reps"] = arb["final_reps"]
                patch["reps_locked"] = True
            return cid, {"status": "locked" if arb["locked"] else "quarantined", "patch": patch}

        done = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            futs = [ex.submit(_one, it) for it in todo]
            try:
                for fut in concurrent.futures.as_completed(futs):
                    done += 1
                    cid, res = fut.result()
                    st = res.get("status")
                    if st == "locked":
                        locked += 1
                        pending_patches[cid] = res["patch"]
                    elif st == "quarantined":
                        quarantined += 1
                        pending_patches[cid] = res["patch"]
                    elif st == "error":
                        errors += 1
                    if len(pending_patches) >= 12:
                        _commit_batch(pending_patches)
                        pending_patches.clear()
                    if progress_cb and (done == 1 or done % 15 == 0 or done == len(todo)):
                        elapsed = time.time() - t0
                        eta = (elapsed / done) * (len(todo) - done) if done else 0.0
                        progress_cb(
                            f"[RepTiebreak5fps {done}/{len(todo)}] locked={locked} split_flagged={quarantined} "
                            f"err={errors} spend=${spend['usd']:.4f} | ETA={eta:.0f}s"
                        )
                    if stop_event.is_set():
                        break
            finally:
                aborted = stop_event.is_set()
                stop_event.set()
                ex.shutdown(wait=not aborted, cancel_futures=aborted)

        if pending_patches:
            _commit_batch(pending_patches)

    return {
        "todo": len(todo),
        "locked": locked,
        "quarantined": quarantined,
        "promoted_golden": promoted_golden,
        "errors": errors,
        "est_usd": round(spend["usd"], 4),
        "aborted": abort_msg.get("msg"),
        "elapsed_sec": round(time.time() - t0, 1),
    }


# ---------------------------------------------------------------------------
# 3. Idempotent Promotion to S:\ArmoryCam\clips\ + Google Drive Backup
# ---------------------------------------------------------------------------

def _slug_to_file_stem(ex_id: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "_", str(ex_id or "Lift")).strip("_")
    return "_".join(part.capitalize() for part in clean.split("_") if part) or "Lift"


def backup_legacy_meta_to_drive(
    legacy_root: Path = ltp.DEFAULT_LEGACY_ROOT,
    drive_meta_root: Path = DEFAULT_DRIVE_META_ROOT,
) -> dict[str, Any]:
    """Mirror manifest.json + plate_refs/ to Google Drive `Backups/ArmoryFit Backup/Legacy_Meta`."""
    if not drive_meta_root.parent.exists():
        return {"ok": False, "skipped": "drive_not_mounted"}
    try:
        drive_meta_root.mkdir(parents=True, exist_ok=True)
        mp = legacy_root / "manifest.json"
        copied = 0
        if mp.exists():
            tmp_dst = drive_meta_root / ".manifest.json.tmp"
            shutil.copy2(mp, tmp_dst)
            os.replace(tmp_dst, drive_meta_root / "manifest.json")
            copied += 1
        refs_src = legacy_root / "plate_refs"
        if refs_src.exists():
            refs_dst = drive_meta_root / "plate_refs"
            refs_dst.mkdir(parents=True, exist_ok=True)
            for f in refs_src.iterdir():
                if f.is_file():
                    shutil.copy2(f, refs_dst / f.name)
                    copied += 1
        return {"ok": True, "files_mirrored": copied, "dest": str(drive_meta_root)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:200]}


def promote_approved_to_armory_clips(
    legacy_root: Path = ltp.DEFAULT_LEGACY_ROOT,
    clips_root: Path = DEFAULT_ARMORY_CLIPS_ROOT,
    drive_clips_root: Path = DEFAULT_DRIVE_CLIPS_ROOT,
    drive_meta_root: Path = DEFAULT_DRIVE_META_ROOT,
) -> dict[str, Any]:
    """Idempotently copy Golden/Approved legacy clips into `S:\\ArmoryCam\\clips\\<YYYY-MM-DD>\\`,
    register/update them in `index.jsonl`, and mirror them to Google Drive `Backups/ArmoryFit Backup/Clips`.
    """
    doc = ltp.load_manifest(legacy_root)
    approved = [
        c for c in doc.get("clips", {}).values()
        if c.get("is_lift") is True
        and c.get("review_status") == "approved"
        and _is_weight_locked(c)
        and _is_reps_locked(c)
    ]
    approved.sort(key=lambda c: (str(c.get("date") or ""), int(c.get("captured_ms") or 0), str(c.get("clip_id") or "")))

    clips_root.mkdir(parents=True, exist_ok=True)
    idx_path = clips_root / "index.jsonl"
    approved_ids = {str(c["clip_id"]) for c in approved}
    drive_avail = drive_clips_root.parent.exists()

    existing_rows: list[dict[str, Any]] = []
    by_legacy_id: dict[str, int] = {}
    removed_unapproved = 0
    if idx_path.exists():
        for ln in idx_path.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            try:
                row = json.loads(ln)
                if isinstance(row, dict):
                    lid = row.get("legacyClipId")
                    if lid and row.get("legacyArchive") and str(lid) not in approved_ids:
                        # Clean up clips that were archived or un-approved since last promote
                        old_lu = str(row.get("lanUrl") or "")
                        if old_lu.startswith("/clips/"):
                            rel_part = old_lu[len("/clips/"):]
                            old_mp4 = clips_root / rel_part
                            if "_leg_" in old_mp4.name:
                                old_mp4.unlink(missing_ok=True)
                                old_mp4.with_suffix(".analytics.json").unlink(missing_ok=True)
                                if drive_avail:
                                    d_old = drive_clips_root / rel_part
                                    d_old.unlink(missing_ok=True)
                                    d_old.with_suffix(".analytics.json").unlink(missing_ok=True)
                        removed_unapproved += 1
                        continue
                    if lid:
                        by_legacy_id[str(lid)] = len(existing_rows)
                    existing_rows.append(row)
            except Exception:
                continue

    promoted_new = 0
    updated_existing = 0
    drive_mirrored = 0
    missing_video = 0
    thumbs_warmed = 0
    manifest_patches: dict[str, dict[str, Any]] = {}
    staged_legacy_entries: dict[str, dict[str, Any]] = {}
    base_clips_resolved = clips_root.resolve()
    thumb_dir = clips_root / ".thumbs"

    def _warm_thumb_200(mp4_file: Path) -> bool:
        try:
            rel_str = mp4_file.resolve().relative_to(base_clips_resolved).as_posix()
            mtime_ns = int(mp4_file.stat().st_mtime_ns)
            digest = hashlib.sha1(f"{rel_str}|{mtime_ns}|v2".encode("utf-8")).hexdigest()[:20]
            thumb_dir.mkdir(parents=True, exist_ok=True)
            cache_p = thumb_dir / f"{digest}_200.jpg"
            if cache_p.is_file() and cache_p.stat().st_size > 200:
                return False
            cap = cv2.VideoCapture(str(mp4_file))
            if not cap.isOpened():
                return False
            try:
                n_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                if n_frames > 10:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, int(n_frames * 0.45))
                ok_r, fr = cap.read()
                if not ok_r or fr is None or fr.size == 0:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    ok_r, fr = cap.read()
                if not ok_r or fr is None or fr.size == 0:
                    return False
                fh, fw = fr.shape[:2]
                tw = 200
                if fw > tw:
                    th = max(2, int(round(fh * (tw / max(1, fw)))) // 2 * 2)
                    fr = cv2.resize(fr, (tw, th), interpolation=cv2.INTER_AREA)
                ok_j, buf = cv2.imencode(".jpg", fr, [int(cv2.IMWRITE_JPEG_QUALITY), 84])
                if not ok_j or len(buf) <= 200:
                    return False
                tmp_t = thumb_dir / f".{digest}_200.{os.getpid()}.tmp"
                tmp_t.write_bytes(buf.tobytes())
                tmp_t.replace(cache_p)
                return True
            finally:
                cap.release()
        except Exception:
            return False

    for c in approved:
        cid = str(c["clip_id"])
        day = str(c.get("date") or "unknown")
        t_rel = c.get("trimmed_rel")
        src = (legacy_root / str(t_rel)) if t_rel else Path(str(c.get("trimmed_path") or c.get("raw_path") or ""))
        if not src.exists():
            missing_video += 1
            continue

        ex_id = str(c.get("final_ex_id") or c.get("ex_id") or "other")
        if ex_id == "rack-pull":
            ex_id = "deadlift"
        w_unknown = bool(c.get("weight_unknown"))
        wt = None if w_unknown else (c.get("final_weight_lb") if c.get("final_weight_lb") is not None else c.get("estimated_total_lb"))
        reps = c.get("final_reps") if c.get("final_reps") is not None else c.get("estimated_reps")
        had_fail = bool(c.get("had_failed_rep"))
        cap_ms = int(c.get("captured_ms") or 0)
        hhmmss = _dt.datetime.fromtimestamp(cap_ms / 1000.0).strftime("%H%M%S") if cap_ms > 0 else "120000"
        short_hash = str(c.get("sha256") or cid)[-6:]
        fname = f"{_slug_to_file_stem(ex_id)}_{hhmmss}_leg_{short_hash}.mp4"

        day_dir = clips_root / day
        day_dir.mkdir(parents=True, exist_ok=True)
        dst_mp4 = day_dir / fname
        lan_url = f"/clips/{day}/{fname}"

        # If clip had a previous promoted file under a different exercise name, clean up old file + sidecar
        prev_lan = str(c.get("promoted_lan_url") or "")
        if prev_lan and prev_lan != lan_url and prev_lan.startswith("/clips/"):
            old_rel = prev_lan[len("/clips/"):]
            old_p = clips_root / old_rel
            if "_leg_" in old_p.name:
                old_p.unlink(missing_ok=True)
                old_p.with_suffix(".analytics.json").unlink(missing_ok=True)
                if drive_avail:
                    d_old = drive_clips_root / old_rel
                    d_old.unlink(missing_ok=True)
                    d_old.with_suffix(".analytics.json").unlink(missing_ok=True)

        if not dst_mp4.exists() or dst_mp4.stat().st_size != src.stat().st_size:
            tmp_mp4 = day_dir / f".{fname}.tmp"
            shutil.copy2(src, tmp_mp4)
            os.replace(tmp_mp4, dst_mp4)

        if _warm_thumb_200(dst_mp4):
            thumbs_warmed += 1

        if drive_avail:
            d_day = drive_clips_root / day
            d_day.mkdir(parents=True, exist_ok=True)
            d_dst = d_day / fname
            if not d_dst.exists() or d_dst.stat().st_size != dst_mp4.stat().st_size:
                shutil.copy2(dst_mp4, d_dst)
                drive_mirrored += 1

        dur_sec = round(float(c.get("trimmed_duration_sec") or c.get("duration_sec") or 0.0), 1)
        idx_entry: dict[str, Any] = {
            "ok": True,
            "legacyArchive": True,
            "legacyClipId": cid,
            "setId": f"legacy_{cid}",
            "exId": ex_id,
            "weightLb": float(wt) if wt is not None else None,
            "weightUnknown": w_unknown,
            "loggedReps": float(reps) if reps is not None else None,
            "hadFailedRep": had_fail,
            "setKind": "f" if had_fail else "n",
            "venue": str(c.get("venue") or "home"),
            "equip": str(c.get("equip") or "bb"),
            "date": day,
            "lanUrl": lan_url,
            "fileName": fname,
            "camera": "Phone Cam",
            "durationSec": dur_sec,
            "startMs": cap_ms,
            "endMs": cap_ms + int(dur_sec * 1000),
            "bytes": dst_mp4.stat().st_size,
        }
        staged_legacy_entries[cid] = idx_entry
        if cid in by_legacy_id:
            existing_rows[by_legacy_id[cid]] = idx_entry
            updated_existing += 1
        else:
            by_legacy_id[cid] = len(existing_rows)
            existing_rows.append(idx_entry)
            promoted_new += 1

        if c.get("promoted_lan_url") != lan_url or not c.get("promoted_to_clips"):
            manifest_patches[cid] = {
                "promoted_to_clips": True,
                "promoted_lan_url": lan_url,
                "promoted_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }

    # Cross-process locked atomic merge into index.jsonl (re-reads latest disk state so concurrent workout clips never clobber)
    if promoted_new or updated_existing or removed_unapproved:
        try:
            from .file_locks import atomic_write_text, clips_index_lock
        except ImportError:
            from file_locks import atomic_write_text, clips_index_lock  # type: ignore[no-redef]
        with clips_index_lock(clips_root):
            fresh_rows: list[dict[str, Any]] = []
            seen_lids: set[str] = set()
            if idx_path.exists():
                for ln in idx_path.read_text(encoding="utf-8", errors="replace").splitlines():
                    if not ln.strip():
                        continue
                    try:
                        row = json.loads(ln)
                    except Exception:
                        continue
                    if not isinstance(row, dict):
                        continue
                    lid = row.get("legacyClipId")
                    if lid and row.get("legacyArchive"):
                        slid = str(lid)
                        if slid not in approved_ids:
                            continue
                        if slid in staged_legacy_entries:
                            if slid not in seen_lids:
                                fresh_rows.append(staged_legacy_entries[slid])
                                seen_lids.add(slid)
                            continue
                        seen_lids.add(slid)
                    fresh_rows.append(row)
            for slid, entry_obj in staged_legacy_entries.items():
                if slid not in seen_lids:
                    fresh_rows.append(entry_obj)
                    seen_lids.add(slid)
            text_idx = ("\n".join(json.dumps(r) for r in fresh_rows) + "\n") if fresh_rows else ""
            atomic_write_text(idx_path, text_idx)

    if manifest_patches:
        def _mut_man(disk_doc: dict[str, Any]) -> None:
            for k, p in manifest_patches.items():
                if k in disk_doc.get("clips", {}):
                    disk_doc["clips"][k].update(p)

        ltp.update_manifest_atomic(_mut_man, legacy_root)

    # Refresh per-clip `.analytics.json` sidecars for any newly promoted Vault clips
    analytics_generated = 0
    if promoted_new or updated_existing:
        try:
            try:
                from . import clip_analytics as _ca
            except ImportError:
                import clip_analytics as _ca  # type: ignore
            profs = _ca._load_profiles_map()
            for r in existing_rows:
                if not r.get("legacyArchive"):
                    continue
                lu = str(r.get("lanUrl") or "")
                if not lu.startswith("/clips/"):
                    continue
                mp4_p = clips_root / lu[len("/clips/"):]
                if not mp4_p.is_file() or _ca.load_clip_analytics(mp4_p, verify_fresh=True) is not None:
                    continue
                ex_id_v = str(r.get("exId") or "")
                doc_an = _ca.analyze_clip_file(
                    mp4_p,
                    ex_id=ex_id_v,
                    camera=str(r.get("camera") or "Phone Cam"),
                    logged_reps=r.get("loggedReps"),
                    cal_profile=_ca._lookup_cal_profile(profs, ex_id_v, ex_id_v, str(r.get("camera") or "Phone Cam")),
                )
                if doc_an:
                    _ca.save_clip_analytics(mp4_p, doc_an, drive_backup_dir=drive_clips_root if drive_avail else None)
                    analytics_generated += 1
        except Exception:
            pass

    meta_bk = backup_legacy_meta_to_drive(legacy_root, drive_meta_root)
    return {
        "ok": True,
        "approved_eligible": len(approved),
        "promoted_new": promoted_new,
        "updated_existing": updated_existing,
        "removed_unapproved": removed_unapproved,
        "thumbs_warmed": thumbs_warmed,
        "drive_clips_mirrored": drive_mirrored,
        "analytics_generated": analytics_generated,
        "missing_video": missing_video,
        "meta_backup": meta_bk,
    }


# ---------------------------------------------------------------------------
# 4. $0 Local OpenCV Cut-Short Failed-Rep / Safety-Pin Trim Healer
# ---------------------------------------------------------------------------

_FAIL_KEYWORDS = ("fail", "safet", "spotter", "miss", "dump", "pin", "bail", "stuck", "stall")


def find_settled_end_sec(
    raw_path: Path,
    cur_end_sec: float,
    dur_sec: float,
    *,
    max_extend_sec: float = 12.0,
    active_pct_thresh: float = 1.25,
) -> float:
    """Scan raw video forward from `cur_end_sec - 0.75s` at 4 Hz in the central rack ROI
    until sustained lifting/bailing motion settles still for >=0.75s (+0.6s settle pad).
    """
    if not raw_path.exists() or dur_sec - cur_end_sec < 1.0:
        return cur_end_sec
    cap = cv2.VideoCapture(str(raw_path))
    if not cap.isOpened():
        return cur_end_sec
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        if fps <= 1.0 or fps > 240.0:
            fps = 30.0
        t_start = max(0.0, cur_end_sec - 0.75)
        t_limit = min(dur_sec - 0.05, cur_end_sec + max_extend_sec)
        stride = max(1, int(round(fps * 0.25)))
        cap.set(cv2.CAP_PROP_POS_MSEC, t_start * 1000.0)
        prev_gray: np.ndarray | None = None
        samples: list[tuple[float, float]] = []
        frame_offset = 0
        while True:
            ts = t_start + (frame_offset / fps)
            if ts > t_limit + 1e-6:
                break
            ok, fr = cap.read()
            if not ok or fr is None:
                break
            h, w = fr.shape[:2]
            # Central 56% width x 64% height isolates active lifter/bar and ignores edge walk-ins
            roi = fr[int(h * 0.18) : int(h * 0.82), int(w * 0.22) : int(w * 0.78)]
            g = cv2.cvtColor(cv2.resize(roi, (144, 144)), cv2.COLOR_BGR2GRAY)
            if prev_gray is not None:
                diff = cv2.absdiff(prev_gray, g)
                pct = float((diff > 16).mean() * 100.0)
                samples.append((round(ts, 3), pct))
            prev_gray = g
            eof = False
            for _ in range(stride - 1):
                if not cap.grab():
                    eof = True
                    break
            if eof:
                break
            frame_offset += stride
    finally:
        cap.release()

    if not samples:
        return cur_end_sec

    # Require genuine active motion within [cur_end - 0.5s .. cur_end + 2.5s] so already-settled clips aren't stretched
    near_window = [pct for t, pct in samples if (cur_end_sec - 0.5) <= t <= (cur_end_sec + 2.5)]
    if not near_window or max(near_window) < active_pct_thresh:
        return cur_end_sec

    last_active_t = cur_end_sec
    quiet_streak = 0
    started_active = False
    for t, pct in samples:
        if pct >= active_pct_thresh:
            started_active = True
            last_active_t = t
            quiet_streak = 0
        elif started_active and t > cur_end_sec:
            quiet_streak += 1
            # 3 consecutive quiet 0.25s steps (0.75s still) = bar has settled on safeties/hooks
            if quiet_streak >= 3:
                break

    healed_end = min(dur_sec, round(last_active_t + 0.6, 2))
    return healed_end if healed_end >= cur_end_sec + 0.8 else cur_end_sec


def heal_cut_short_failed_rep_clips(
    root: Path = ltp.DEFAULT_LEGACY_ROOT,
    *,
    progress_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Find failed-rep / safety-pin clips where Stage 2 cut off before the bar settled, and re-trim via NVENC."""
    doc = ltp.load_manifest(root)
    candidates: list[dict[str, Any]] = []
    for c in doc.get("clips", {}).values():
        if c.get("is_lift") is not True or c.get("review_status") == "non_lift":
            continue
        # Skip if user already manually adjusted final_end_sec differently from Stage 2 end_sec
        if c.get("final_end_sec") is not None and c.get("end_sec") is not None and abs(float(c["final_end_sec"]) - float(c["end_sec"])) > 0.25:
            continue
        dur = float(c.get("duration_sec") or 0.0)
        te = float(c.get("trim_end_sec") or c.get("end_sec") or dur)
        if dur - te < 1.2:
            continue
        rsn = str(c.get("reason") or "").lower()
        if bool(c.get("had_failed_rep")) or any(k in rsn for k in _FAIL_KEYWORDS):
            candidates.append(dict(c))

    healed: list[dict[str, Any]] = []
    checked = 0
    for c in candidates:
        checked += 1
        cid = str(c["clip_id"])
        raw_p = Path(str(c.get("raw_path") or ""))
        dur = float(c.get("duration_sec") or 0.0)
        s_sec = float(c.get("final_start_sec") if c.get("final_start_sec") is not None else (c.get("trim_start_sec") or c.get("start_sec") or 0.0))
        old_end = float(c.get("trim_end_sec") or c.get("end_sec") or dur)
        new_end = find_settled_end_sec(raw_p, old_end, dur)
        if new_end < old_end + 0.8:
            continue
        tres = lp.render_trimmed_clip(c, s_sec, new_end, root)
        if not tres.get("ok"):
            continue
        patch = {
            **tres,
            "end_sec": tres["trim_end_sec"],
            "final_end_sec": tres["trim_end_sec"],
            "healed_cut_short_from_sec": round(old_end, 2),
        }

        def _mut(disk_doc: dict[str, Any], _cid: str = cid, _p: dict[str, Any] = patch) -> None:
            if _cid in disk_doc.get("clips", {}):
                disk_doc["clips"][_cid].update(_p)

        ltp.update_manifest_atomic(_mut, root)
        rec = {"clip_id": cid, "date": c.get("date"), "ex_id": c.get("ex_id"), "old_end": round(old_end, 2), "new_end": round(tres["trim_end_sec"], 2), "dur": round(dur, 2)}
        healed.append(rec)
        if progress_cb:
            progress_cb(f"[HealTrim] {cid} ({c.get('date')} {c.get('ex_id')}): {old_end:.1f}s -> {tres['trim_end_sec']:.1f}s / {dur:.1f}s")

    # Re-sync any Golden clips whose trimmed MP4 grew
    prom = promote_approved_to_armory_clips(legacy_root=root)
    return {"candidates_checked": checked, "healed_count": len(healed), "healed": healed, "promoted_sync": prom}


# ---------------------------------------------------------------------------
# 5. $0 Local 8 Hz GPU Pose Start/End Trim Refiner (Deadlift Pull-Onset Snap)
# ---------------------------------------------------------------------------

_DEADLIFT_EX_SLUGS = frozenset({
    "deadlift",
    "sumo-deadlift",
    "paused-deadlift",
    "romanian-deadlift",
    "smith-machine-romanian-deadlift",
})


def _decode_window_frames_8hz(raw_path: Path, win_s: float, win_e: float, target_fps: float = 8.0) -> tuple[list[float], list[np.ndarray]]:
    """Fast 8 Hz 384x384 letterboxed BGR decode via FFmpeg (auto-rotated, GPU-ready) with OpenCV fallback."""
    dur_win = max(0.5, float(win_e) - float(win_s))
    ff = lp._resolve_ffmpeg() if hasattr(lp, "_resolve_ffmpeg") else shutil.which("ffmpeg")
    if ff:
        cmd = [
            str(ff),
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{max(0.0, win_s):.3f}",
            "-i",
            str(raw_path),
            "-t",
            f"{dur_win:.3f}",
            "-vf",
            f"fps={target_fps:.2f},scale=384:384:force_original_aspect_ratio=decrease,pad=384:384:(ow-iw)/2:(oh-ih)/2",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "-",
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=30)
            frame_bytes = 384 * 384 * 3
            n_frames = len(proc.stdout) // frame_bytes
            if proc.returncode == 0 and n_frames >= 4:
                arr = np.frombuffer(proc.stdout[: n_frames * frame_bytes], dtype=np.uint8).reshape(n_frames, 384, 384, 3)
                ts_list = [win_s + (i / target_fps) for i in range(n_frames)]
                return ts_list, [arr[i] for i in range(n_frames)]
        except Exception:
            pass

    # Fallback: OpenCV VideoCapture
    cap = cv2.VideoCapture(str(raw_path))
    if not cap.isOpened():
        return [], []
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        if fps <= 1.0 or fps > 240.0:
            fps = 30.0
        stride = max(1, int(round(fps / target_fps)))
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, win_s) * 1000.0)
        ts_list: list[float] = []
        frames: list[np.ndarray] = []
        f_idx = 0
        while True:
            t = win_s + (f_idx / fps)
            if t > win_e + 0.05:
                break
            ok, fr = cap.read()
            if not ok or fr is None:
                break
            h, w = fr.shape[:2]
            scale = min(384.0 / max(1, w), 384.0 / max(1, h))
            nw, nh = max(2, int(round(w * scale))), max(2, int(round(h * scale)))
            rz = cv2.resize(fr, (nw, nh))
            canvas = np.zeros((384, 384, 3), dtype=np.uint8)
            y0, x0 = (384 - nh) // 2, (384 - nw) // 2
            canvas[y0 : y0 + nh, x0 : x0 + nw] = rz
            ts_list.append(t)
            frames.append(canvas)
            eof = False
            for _ in range(stride - 1):
                if not cap.grab():
                    eof = True
                    break
            if eof:
                break
            f_idx += stride
        return ts_list, frames
    finally:
        cap.release()


def refine_legacy_deadlift_trim_bounds(
    raw_path: Path,
    *,
    ex_id: str,
    start_sec: float,
    end_sec: float,
    duration_sec: float,
    lead_in_sec: float = 1.2,
    had_failed_rep: bool = False,
) -> dict[str, Any]:
    """Snap a rough Stage-2 deadlift trim start/end to exact Rep-1 floor break and floor settle using 8 Hz GPU pose."""
    ex = str(ex_id or "").lower().strip()
    dur = max(0.0, float(duration_sec or 0.0))
    s2_s = max(0.0, float(start_sec or 0.0))
    s2_e = min(dur, float(end_sec or dur)) if dur > 0 else float(end_sec or 0.0)

    if ex not in _DEADLIFT_EX_SLUGS and "deadlift" not in ex:
        return {"refined": False, "start_sec": round(s2_s, 2), "end_sec": round(s2_e, 2), "method": "not_deadlift"}
    if not raw_path.is_file() or dur <= 2.0:
        return {"refined": False, "start_sec": round(s2_s, 2), "end_sec": round(s2_e, 2), "method": "no_raw"}

    win_s = max(0.0, s2_s - 6.0)
    win_e = min(dur, max(s2_e + 3.0, s2_s + 5.5))
    ts_raw, frames = _decode_window_frames_8hz(raw_path, win_s, win_e, target_fps=8.0)
    if len(frames) < 8:
        return {"refined": False, "start_sec": round(s2_s, 2), "end_sec": round(s2_e, 2), "method": "decode_short"}

    model = ld.get_pose_model()
    if model is None:
        return {"refined": False, "start_sec": round(s2_s, 2), "end_sec": round(s2_e, 2), "method": "no_pose_model"}

    try:
        import torch as _torch
        device = "cuda:0" if _torch.cuda.is_available() else "cpu"
    except Exception:
        device = "cpu"
    ts_l: list[float] = []
    sh_l: list[float] = []
    hip_l: list[float] = []
    wr_l: list[float] = []

    batch_sz = pb.resolve_pose_batch_size(model, default_batch=8)
    preds = pb.predict_pose_chunked(
        model,
        frames,
        imgsz=384,
        conf=0.25,
        half=False,
        verbose=False,
        device=device,
        batch_size=batch_sz,
    )
    for j, res in enumerate(preds):
        t_cur = ts_raw[j]
        if res.keypoints is None or len(res.keypoints.data) == 0 or res.boxes is None or len(res.boxes.xyxy) == 0:
            continue
        boxes = res.boxes.xyxy.cpu().numpy()
        areas = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
        pi = int(np.argmax(areas))
        kp = res.keypoints.data[pi].cpu().numpy()
        h_img = 384.0

        def _my(idxs: tuple[int, int]) -> float:
            ys = [float(kp[idx, 1]) / h_img for idx in idxs if float(kp[idx, 2]) > 0.25]
            return float(np.mean(ys)) if ys else float("nan")

        sh_y = _my((5, 6))
        hip_y = _my((11, 12))
        wr_y = _my((9, 10))
        # Clamp post-set raised arms/celebrations: deadlift wrists never rise above shoulders
        if np.isfinite(wr_y) and np.isfinite(sh_y) and wr_y < sh_y:
            wr_y = sh_y + 0.05
        ts_l.append(t_cur)
        sh_l.append(sh_y)
        hip_l.append(hip_y)
        wr_l.append(wr_y)

    if len(ts_l) < 8:
        fb_s = max(0.0, round(s2_s - 2.0, 2)) if (s2_s > 0.5 and (s2_e - s2_s) < 7.0) else round(s2_s, 2)
        return {"refined": fb_s < s2_s - 0.1, "start_sec": fb_s, "end_sec": round(s2_e, 2), "method": "fallback_pad"}

    ts = np.array(ts_l, dtype=np.float64)
    sh = np.array(sh_l, dtype=np.float64)
    hip = np.array(hip_l, dtype=np.float64)
    wr = np.array(wr_l, dtype=np.float64)
    for arr in (sh, hip, wr):
        g = np.isfinite(arr)
        if g.sum() >= 3:
            arr[~g] = np.interp(ts[~g], ts[g], arr[g])

    if not (np.isfinite(sh).all() and np.isfinite(hip).all()):
        fb_s = max(0.0, round(s2_s - 2.0, 2)) if (s2_s > 0.5 and (s2_e - s2_s) < 7.0) else round(s2_s, 2)
        return {"refined": fb_s < s2_s - 0.1, "start_sec": fb_s, "end_sec": round(s2_e, 2), "method": "fallback_pad"}

    kern = np.array([0.25, 0.5, 0.25], dtype=np.float64)
    sh_s = np.convolve(np.pad(sh, 1, mode="edge"), kern, mode="valid")
    hip_s = np.convolve(np.pad(hip, 1, mode="edge"), kern, mode="valid")
    wr_s = np.convolve(np.pad(wr, 1, mode="edge"), kern, mode="valid") if np.isfinite(wr).all() else sh_s
    sig = 0.45 * sh_s + 0.30 * wr_s + 0.25 * hip_s

    # Anchor strictly on the FIRST qualifying Rep-1 lockout peak near Stage 2's start
    search_start = max(win_s + 0.4, s2_s - 2.0)
    search_end = min(max(s2_e - 0.15, s2_s + 1.5), s2_s + 5.0)
    cand_peaks: list[tuple[int, int, float]] = []
    for i in range(2, len(ts) - 2):
        if ts[i] < search_start or ts[i] > search_end:
            continue
        lo_i = max(0, i - 4)
        hi_i = min(len(ts), i + 5)
        if sig[i] > float(np.min(sig[lo_i:hi_i])) + 1e-6:
            continue
        pre = np.where((ts >= max(win_s, ts[i] - 4.5)) & (ts <= ts[i]))[0]
        if len(pre) < 3:
            continue
        bot_i = int(pre[int(np.argmax(sig[pre]))])
        amp = float(sig[bot_i] - sig[i])
        if amp >= 0.065:
            cand_peaks.append((i, bot_i, amp))

    if not cand_peaks:
        mask = (ts >= search_start) & (ts <= search_end)
        if mask.any():
            idxs = np.where(mask)[0]
            pi = int(idxs[int(np.argmin(sig[idxs]))])
            pre = np.where((ts >= max(win_s, ts[pi] - 4.5)) & (ts <= ts[pi]))[0]
            if len(pre) >= 3:
                bi = int(pre[int(np.argmax(sig[pre]))])
                amp = float(sig[bi] - sig[pi])
                if amp >= 0.05:
                    cand_peaks.append((pi, bi, amp))

    if not cand_peaks:
        fb_s = max(0.0, round(s2_s - 2.0, 2)) if (s2_s > 0.5 and (s2_e - s2_s) < 7.0) else round(s2_s, 2)
        return {"refined": fb_s < s2_s - 0.1, "start_sec": fb_s, "end_sec": round(s2_e, 2), "method": "fallback_pad"}

    peak_i, bot_i, amp = cand_peaks[0]
    thresh = float(sig[bot_i] - 0.08 * amp)
    onset_i = bot_i
    for k in range(peak_i, bot_i - 1, -1):
        if sig[k] >= thresh:
            onset_i = k
            break
    t_break = float(ts[onset_i])
    raw_new_s = max(0.0, t_break - float(lead_in_sec))
    # Never clip later than Stage 2's start and cap backward shift to 5.5s so prior sets aren't pulled in
    new_s = round(max(max(0.0, s2_s - 5.5), min(s2_s, raw_new_s)), 2)

    # Check end boundary: if final rep is still mid-air above the floor trough at s2_e, extend until settled
    new_e = round(s2_e, 2)
    if not had_failed_rep and s2_e < dur - 0.35:
        end_idx = int(np.argmin(np.abs(ts - s2_e)))
        floor_y = float(sig[bot_i])
        if sig[end_idx] < floor_y - 0.25 * amp:
            for k in range(end_idx, len(ts)):
                if sig[k] >= floor_y - 0.12 * amp:
                    new_e = round(min(dur, float(ts[k]) + 0.6), 2)
                    break

    changed = abs(new_s - s2_s) >= 0.35 or abs(new_e - s2_e) >= 0.35
    return {
        "refined": changed,
        "start_sec": new_s if abs(new_s - s2_s) >= 0.35 else round(s2_s, 2),
        "end_sec": new_e if abs(new_e - s2_e) >= 0.35 else round(s2_e, 2),
        "break_sec": round(t_break, 2),
        "peak_sec": round(float(ts[peak_i]), 2),
        "amp": round(amp, 3),
        "method": "gpu_pose_8hz",
    }


def refine_existing_legacy_deadlift_trims(
    root: Path = ltp.DEFAULT_LEGACY_ROOT,
    *,
    force: bool = False,
    progress_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Batch-refine all existing Legacy Deadlift clips with 8 Hz GPU pose start/end snapping & NVENC re-trim."""
    doc = ltp.load_manifest(root)
    targets: list[dict[str, Any]] = []
    for c in doc.get("clips", {}).values():
        if c.get("is_lift") is not True or c.get("review_status") in ("non_lift", "archived"):
            continue
        ex = str(c.get("final_ex_id") or c.get("ex_id") or "").lower()
        if ex not in _DEADLIFT_EX_SLUGS and "deadlift" not in ex:
            continue
        if not force and c.get("gpu_trim_refined"):
            continue
        # Preserve any clip where the user manually edited final_start_sec differently from Stage 2 start_sec
        if (
            not force
            and c.get("final_start_sec") is not None
            and c.get("start_sec") is not None
            and abs(float(c["final_start_sec"]) - float(c["start_sec"])) > 0.35
        ):
            continue
        raw_p = Path(str(c.get("raw_path") or ""))
        if not raw_p.is_file():
            continue
        targets.append(dict(c))

    targets.sort(key=lambda c: (str(c.get("date") or ""), int(c.get("captured_ms") or 0)))
    refined_count = 0
    retrimmed_count = 0
    fallback_count = 0
    unchanged_count = 0
    errors = 0
    details: list[dict[str, Any]] = []

    for i, c in enumerate(targets, 1):
        cid = str(c["clip_id"])
        ex = str(c.get("final_ex_id") or c.get("ex_id") or "deadlift")
        dur = float(c.get("duration_sec") or 0.0)
        cur_s = float(c.get("start_sec") if c.get("start_sec") is not None else (c.get("trim_start_sec") or 0.0))
        cur_e = float(c.get("final_end_sec") if c.get("final_end_sec") is not None else (c.get("end_sec") or dur))
        ref = refine_legacy_deadlift_trim_bounds(
            Path(str(c["raw_path"])),
            ex_id=ex,
            start_sec=cur_s,
            end_sec=cur_e,
            duration_sec=dur,
            had_failed_rep=bool(c.get("had_failed_rep")),
        )
        if ref.get("method") == "fallback_pad":
            fallback_count += 1
        new_s = float(ref["start_sec"])
        new_e = float(ref["end_sec"])

        if ref.get("refined"):
            tres = lp.render_trimmed_clip(c, new_s, new_e, root)
            if not tres.get("ok"):
                errors += 1
                continue
            patch = {
                **tres,
                "start_sec": tres["trim_start_sec"],
                "end_sec": tres["trim_end_sec"],
                "final_start_sec": tres["trim_start_sec"],
                "final_end_sec": tres["trim_end_sec"],
                "stage2_raw_start_sec": round(cur_s, 2),
                "gpu_trim_refined": True,
                "gpu_trim_method": ref["method"],
                **({"gpu_trim_break_sec": ref["break_sec"]} if "break_sec" in ref else {}),
            }
            refined_count += 1
            retrimmed_count += 1
            details.append({
                "clip_id": cid,
                "date": c.get("date"),
                "ex": ex,
                "old_s": round(cur_s, 2),
                "new_s": round(tres["trim_start_sec"], 2),
                "old_e": round(cur_e, 2),
                "new_e": round(tres["trim_end_sec"], 2),
                "method": ref["method"],
            })
        else:
            patch = {
                "gpu_trim_refined": True,
                "gpu_trim_method": ref.get("method") or "unchanged",
                **({"gpu_trim_break_sec": ref["break_sec"]} if "break_sec" in ref else {}),
            }
            unchanged_count += 1

        def _mut(disk_doc: dict[str, Any], _cid: str = cid, _p: dict[str, Any] = patch) -> None:
            if _cid in disk_doc.get("clips", {}):
                disk_doc["clips"][_cid].update(_p)

        ltp.update_manifest_atomic(_mut, root)
        if progress_cb and (i % 10 == 0 or i == len(targets)):
            progress_cb(f"[{i}/{len(targets)}] refined={refined_count} unchanged={unchanged_count} fallback={fallback_count} errors={errors}")

    prom = promote_approved_to_armory_clips(legacy_root=root)
    return {
        "ok": True,
        "targets": len(targets),
        "refined": refined_count,
        "retrimmed": retrimmed_count,
        "unchanged": unchanged_count,
        "fallback": fallback_count,
        "errors": errors,
        "details": details,
        "promoted_sync": prom,
    }

