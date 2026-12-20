"""Gemini native video referee supporting ``360p @ 2 fps`` and ``720p @ 4 fps HIGH``.

Compresses clips via ``ffmpeg`` into inline H.264 MP4s (audio stripped), sends
raw video bytes to ``gemini-3.5-flash`` with Dave's exact two-rule trim standard:
- Barbell / Smith / Weight-Stack Machines: right before plates/stack first move
  to right after they sit completely still on the rack/stack (~2 frames).
- Dumbbells / Pull-Ups / Sit-Ups: right before the first rep movement begins
  to right after the final rep finishes.

Usage:
    python server/armory_cam/gemini_video_referee.py --pilot --quality 720p4
    python server/armory_cam/gemini_video_referee.py --date 2026-12-18 --quality 720p4
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any

import cv2

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import export_temporal_dataset as etd  # noqa: E402
import gemini_vision_triage as gvt  # noqa: E402

DEFAULT_ROOT = Path(r"S:\ArmoryCam")
DEFAULT_MODEL = "gemini-flash-latest"
INLINE_MAX_BYTES = 13 * 1024 * 1024

VALID_VERDICTS = (
    "CLEAN",
    "TRIM_LOOSE",
    "CUT_SHORT",
    "NOT_A_LIFT",
    "MULTI_SET",
    "NEEDS_HUMAN_REVIEW",
)

RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": list(VALID_VERDICTS)},
        "set_count": {"type": "integer"},
        "start_sec": {"type": "number", "nullable": True},
        "end_sec": {"type": "number", "nullable": True},
        "estimated_reps": {"type": "integer", "nullable": True},
        "confidence": {"type": "number"},
        "reason": {"type": "string"},
    },
    "required": [
        "verdict",
        "set_count",
        "start_sec",
        "end_sec",
        "estimated_reps",
        "confidence",
        "reason",
    ],
}

SYSTEM_INSTRUCTIONS = """You are reviewing a gym workout video clip from 0.0s to the end.
Use this uniform ~0.5s trim boundary standard depending on the equipment:
1. Barbell, Smith Machine, and Cable/Weight-Stack Machines:
   - Exact start (`start_sec`): ~0.5 seconds before the plates/bar/weight stack first move (unrack or first stack lift).
   - Exact end (`end_sec`): ~0.5 seconds after the plates/bar/weight stack come to rest on the rack or stack.
2. Dumbbells, Pull-Ups, and Sit-Ups (free-moving body/weights):
   - Exact start (`start_sec`): ~0.5 seconds before the first rep movement begins (ignore walking in or idle setup).
   - Exact end (`end_sec`): ~0.5 seconds after the final rep finishes.

Keep `start_sec` and `end_sec` strictly within `[0.0, video_duration_sec]`.

Classify what is in the video:
- CLEAN: One complete exercise set. A tight clip within ±0.5s of the target start/end IS CLEAN — do NOT call it CUT_SHORT just because there is no long idle lead-in or walk-away.
- TRIM_LOOSE: One complete set, PLUS substantial extra idle time (4+ seconds of empty room, walking in/out, resting, or unloading) before `start_sec` or after `end_sec`.
- CUT_SHORT: The first rep/unrack is clearly already missed at 0.0s, OR the video cuts off while the lifter is still doing active reps or before the plates/stack settle.
- MULTI_SET: More than one separate full exercise set separated by a rest break is recorded inside this single video.
- NOT_A_LIFT: No actual exercise set happens anywhere in the video (only empty gym, walking around, sitting/resting, adjusting gear, or glitch video < 2s).
- NEEDS_HUMAN_REVIEW: Truly unclear even with full video motion.

Provide `set_count` (0 for NOT_A_LIFT, 1 for normal set, 2+ for MULTI_SET), `start_sec` and `end_sec` of the main active set (null if NOT_A_LIFT), and `estimated_reps` if countable (null if unclear/NOT_A_LIFT). Keep `reason` <= 160 chars."""


def clamp_trim_bounds(
    start_sec: Any,
    end_sec: Any,
    duration_sec: float,
) -> tuple[float | None, float | None, bool]:
    """Clamp predicted `(start_sec, end_sec)` strictly to `[0.0, duration_sec]`."""
    dur = max(0.0, float(duration_sec))
    clamped = False
    s_out: float | None = None
    e_out: float | None = None
    if start_sec is not None:
        raw_s = float(start_sec)
        s_out = round(max(0.0, min(dur, raw_s)), 2)
        if abs(s_out - raw_s) > 0.01:
            clamped = True
    if end_sec is not None:
        raw_e = float(end_sec)
        e_out = round(max(0.0, min(dur, raw_e)), 2)
        if abs(e_out - raw_e) > 0.01:
            clamped = True
    if s_out is not None and e_out is not None and s_out > e_out:
        s_out, e_out = e_out, s_out
        clamped = True
    return s_out, e_out, clamped


def probe_duration(path: Path) -> float:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return 0.0
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
        if fps <= 1.0 or fps > 120.0:
            fps = 24.0
        nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        return float(nf / fps) if fps > 0 else 0.0
    finally:
        cap.release()


def resolve_ffmpeg() -> str:
    hit = shutil.which("ffmpeg")
    if hit:
        return hit
    for cand in (
        Path(r"C:\Users\davef\Tools\ffmpeg\bin\ffmpeg.exe"),
        Path(r"C:\ffmpeg\bin\ffmpeg.exe"),
    ):
        if cand.exists():
            return str(cand)
    raise RuntimeError("ffmpeg executable not found on PATH or C:\\Users\\davef\\Tools\\ffmpeg\\bin\\ffmpeg.exe")


def _run_ffmpeg_transcode(src: Path, dst: Path, *, height: int, fps: float, crf: int, short_edge: bool = False) -> bytes:
    scale_expr = (
        f"scale='if(gte(iw,ih),-2,{height})':'if(gte(iw,ih),{height},-2)'"
        if short_edge
        else f"scale=-2:{height}"
    )
    cmd = [
        resolve_ffmpeg(),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(src),
        "-vf",
        f"fps={fps},{scale_expr}",
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-an",
        "-movflags",
        "+faststart",
        str(dst),
    ]
    subprocess.run(cmd, check=True, timeout=180)
    return dst.read_bytes()


def compress_video_for_referee(src: Path, dst: Path, dur_sec: float, quality: str = "720p4") -> tuple[bytes, float, int]:
    """Transcode video to compact inline H.264 MP4 returning ``(bytes, used_fps, used_height)``."""
    if quality == "360p2":
        target_fps = 2.0 if dur_sec <= 90.0 else 0.5
        data = _run_ffmpeg_transcode(src, dst, height=360, fps=target_fps, crf=30)
        return data, target_fps, 360

    if quality == "short480_4fps":
        if dur_sec <= 90.0:
            target_fps = 4.0
        elif dur_sec <= 240.0:
            target_fps = 2.0
        else:
            target_fps = 1.0
        data = _run_ffmpeg_transcode(src, dst, height=480, fps=target_fps, crf=28, short_edge=True)
        if len(data) > INLINE_MAX_BYTES and target_fps > 2.0:
            target_fps = 2.0
            data = _run_ffmpeg_transcode(src, dst, height=480, fps=target_fps, crf=28, short_edge=True)
        if len(data) > INLINE_MAX_BYTES and target_fps > 1.0:
            target_fps = 1.0
            data = _run_ffmpeg_transcode(src, dst, height=480, fps=target_fps, crf=30, short_edge=True)
        if len(data) > INLINE_MAX_BYTES:
            data = _run_ffmpeg_transcode(src, dst, height=360, fps=0.5, crf=32, short_edge=True)
            return data, 0.5, 360
        return data, target_fps, 480

    # 720p4 (max detail inside Gemini's HIGH resolution grid)
    if dur_sec <= 90.0:
        target_fps = 4.0
    elif dur_sec <= 240.0:
        target_fps = 1.0
    else:
        target_fps = 0.5

    data = _run_ffmpeg_transcode(src, dst, height=720, fps=target_fps, crf=28)
    if len(data) > INLINE_MAX_BYTES and target_fps > 2.0:
        target_fps = 2.0
        data = _run_ffmpeg_transcode(src, dst, height=720, fps=target_fps, crf=28)
    if len(data) > INLINE_MAX_BYTES and target_fps > 1.0:
        target_fps = 1.0
        data = _run_ffmpeg_transcode(src, dst, height=720, fps=target_fps, crf=30)
    if len(data) > INLINE_MAX_BYTES:
        data = _run_ffmpeg_transcode(src, dst, height=480, fps=0.5, crf=32)
        return data, 0.5, 480
    return data, target_fps, 720


def _load_clip_meta(root: Path) -> tuple[dict[str, Path], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    mp4s = {p.name: p for p in (root / "clips").rglob("*.mp4") if ".trash" not in p.parts}
    index_rows: dict[str, dict[str, Any]] = {}
    idx_path = root / "clips" / "index.jsonl"
    if idx_path.exists():
        for ln in idx_path.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                r = json.loads(ln)
                if r.get("fileName"):
                    index_rows[str(r["fileName"])] = r
    five_still: dict[str, dict[str, Any]] = {}
    triage_path = root / "audits" / "gemini_vision_triage.jsonl"
    if triage_path.exists():
        for ln in triage_path.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                r = json.loads(ln)
                five_still[str(r["file_name"])] = r
    return mp4s, index_rows, five_still


def _make_clip_record(
    fn: str,
    bucket: str,
    mp4s: dict[str, Path],
    gt_by_file: dict[str, dict[str, Any]],
    index_rows: dict[str, dict[str, Any]],
    five_still: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    p = mp4s[fn]
    dur = probe_duration(p)
    gt = gt_by_file.get(fn)
    meta = index_rows.get(fn, {})
    fs = five_still.get(fn, {})
    return {
        "file_name": fn,
        "mp4_path": str(p),
        "date": str((gt or {}).get("date") or p.parent.name),
        "ex_name": str((gt or {}).get("exName") or meta.get("exName") or fs.get("ex_name") or fn),
        "camera": str(meta.get("camera") or fs.get("camera") or "unknown"),
        "duration_sec": round(dur, 2),
        "logged_reps": (gt or {}).get("groundTruthReps") or (gt or {}).get("loggedReps") or meta.get("loggedReps"),
        "gt_bucket": bucket,
        "gt_auto_status": (gt or {}).get("autoStatus"),
        "gt_source": (gt or {}).get("source"),
        "gt_trim_start": (gt or {}).get("trimStartSec"),
        "gt_trim_end": (gt or {}).get("trimEndSec"),
        "gt_orig_dur": (gt or {}).get("origDurSec"),
        "five_still_verdict": fs.get("verdict"),
        "five_still_reason": fs.get("reason"),
    }


def select_pilot_clips(root: Path) -> list[dict[str, Any]]:
    """Select the exact same 15 pilot clips as the 360p2 run for apples-to-apples comparison."""
    gt_by_file = etd.load_ground_truth_by_file(root)
    mp4s, index_rows, five_still = _load_clip_meta(root)

    prev_pilot = root / "audits" / "gemini_video_referee_pilot.json"
    if prev_pilot.exists():
        prev_doc = json.loads(prev_pilot.read_text(encoding="utf-8"))
        prev_list = prev_doc.get("results") or []
        if prev_list:
            picks: list[dict[str, Any]] = []
            for row in prev_list:
                fn = str(row.get("file_name") or "")
                bucket = str(row.get("gt_bucket") or "")
                if fn in mp4s:
                    picks.append(_make_clip_record(fn, bucket, mp4s, gt_by_file, index_rows, five_still))
            if picks:
                return picks

    # Fallback selection if baseline JSON doesn't exist
    picks = []
    used: set[str] = set()
    for fn, bucket in (
        ("Rear_Delt_Fly_200201_3faded.mp4", "MULTI_SET"),
        ("Chest_Fly_Machine_195635_beabfc.mp4", "CUT_SHORT"),
        ("Rear_Delt_Fly_203619_5415be.mp4", "CUT_SHORT"),
        ("Barbell_Bench_Press_173352_c5be3f.mp4", "NOT_A_LIFT"),
        ("Standing_Calf_Raise_185907_83c6b8.mp4", "NOT_A_LIFT"),
        ("Upper_2_190623_13ce56.mp4", "NOT_A_LIFT"),
    ):
        if fn in mp4s and fn not in used:
            used.add(fn)
            picks.append(_make_clip_record(fn, bucket, mp4s, gt_by_file, index_rows, five_still))
    return picks


def select_date_clips(root: Path, target_date: str) -> list[dict[str, Any]]:
    """Select all human-reviewed GT clips from a specific workout date (e.g. 2026-12-18)."""
    gt_by_file = etd.load_ground_truth_by_file(root)
    mp4s, index_rows, five_still = _load_clip_meta(root)
    picks: list[dict[str, Any]] = []
    for fn, gt in sorted(gt_by_file.items()):
        if str(gt.get("date") or "") != target_date:
            continue
        if str(gt.get("source") or "").lower() == "auto_verified":
            continue
        if fn not in mp4s:
            continue
        bucket = gvt._gt_expected_label(gt) or "CLEAN"
        picks.append(_make_clip_record(fn, bucket, mp4s, gt_by_file, index_rows, five_still))
    return picks


def call_video_referee(
    client: Any,
    model_name: str,
    clip: dict[str, Any],
    temp_dir: Path,
    *,
    quality: str = "720p4",
    thinking: str = "high",
) -> dict[str, Any]:
    from google.genai import types  # type: ignore

    src = Path(clip["mp4_path"])
    dst = temp_dir / f"{src.stem}_{quality}.mp4"
    mp4_bytes, used_fps, used_h = compress_video_for_referee(src, dst, float(clip["duration_sec"]), quality=quality)

    if hasattr(types, "VideoMetadata"):
        try:
            vm = types.VideoMetadata(fps=used_fps)
            part = types.Part(
                inline_data=types.Blob(data=mp4_bytes, mime_type="video/mp4"),
                video_metadata=vm,
            )
        except Exception:
            part = types.Part.from_bytes(data=mp4_bytes, mime_type="video/mp4")
    else:
        part = types.Part.from_bytes(data=mp4_bytes, mime_type="video/mp4")

    reps_s = f"{clip['logged_reps']}" if clip.get("logged_reps") is not None else "unknown"
    prompt = (
        f"Exercise: {clip['ex_name']}\n"
        f"Camera: {clip['camera']}\n"
        f"Video duration: {clip['duration_sec']:.1f}s (sampled at {used_fps:g} fps, {used_h}p)\n"
        f"Logged reps: {reps_s}\n"
        "Watch the entire clip from 0.0s to the end and classify it."
    )

    def _make_cfg(thinking_mode: str) -> Any:
        kwargs: dict[str, Any] = {
            "system_instruction": SYSTEM_INSTRUCTIONS,
            "temperature": 0.0,
            "response_mime_type": "application/json",
            "response_schema": RESPONSE_SCHEMA,
        }
        if quality == "720p4" and hasattr(types, "MediaResolution"):
            kwargs["media_resolution"] = types.MediaResolution.MEDIA_RESOLUTION_HIGH
        if thinking_mode != "none" and hasattr(types, "ThinkingConfig"):
            if thinking_mode == "off":
                kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
            elif hasattr(types, "ThinkingLevel"):
                lvl = getattr(types.ThinkingLevel, thinking_mode.upper(), None)
                if lvl is not None:
                    kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=lvl)
        return types.GenerateContentConfig(**kwargs)

    cur_thinking = thinking
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=[part, prompt],
                config=_make_cfg(cur_thinking),
            )
            data = json.loads((resp.text or "").strip())
            verdict = str(data.get("verdict") or "NEEDS_HUMAN_REVIEW").upper().strip()
            if verdict not in VALID_VERDICTS:
                verdict = "NEEDS_HUMAN_REVIEW"
            est_reps = data.get("estimated_reps")
            s_clamped, e_clamped, was_clamped = clamp_trim_bounds(
                data.get("start_sec"),
                data.get("end_sec"),
                float(clip["duration_sec"]),
            )
            out: dict[str, Any] = {
                **clip,
                "model": model_name,
                "model_version": getattr(resp, "model_version", None),
                "thinking": cur_thinking,
                "quality": quality,
                "video_kb": round(len(mp4_bytes) / 1024.0, 1),
                "sampled_fps": used_fps,
                "video_height": used_h,
                "video_verdict": verdict,
                "set_count": int(data.get("set_count") or 0),
                "start_sec": s_clamped,
                "end_sec": e_clamped,
                "raw_end_clamped": bool(was_clamped),
                "estimated_reps": est_reps,
                "confidence": round(max(0.0, min(1.0, float(data.get("confidence") or 0.0))), 3),
                "reason": str(data.get("reason") or "").replace("\n", " ").strip()[:160],
            }
            ts, te, od = clip.get("gt_trim_start"), clip.get("gt_trim_end"), clip.get("gt_orig_dur")
            if (
                ts is not None
                and te is not None
                and (od is None or abs(float(od) - float(clip["duration_sec"])) <= 1.0)
                and out["start_sec"] is not None
                and out["end_sec"] is not None
            ):
                out["start_err_sec"] = round(abs(float(out["start_sec"]) - float(ts)), 2)
                out["end_err_sec"] = round(abs(float(out["end_sec"]) - float(te)), 2)
            if (
                clip.get("gt_bucket") != "NOT_A_LIFT"
                and est_reps is not None
                and clip.get("logged_reps") is not None
            ):
                try:
                    out["rep_err"] = round(abs(float(est_reps) - float(clip["logged_reps"])), 1)
                except (TypeError, ValueError):
                    pass
            return out
        except Exception as exc:
            last_exc = exc
            msg = str(exc).upper()
            if "402" in msg or "RESOURCE_EXHAUSTED" in msg or "429" in msg:
                raise
            if cur_thinking != "none" and "THINKING" in msg:
                cur_thinking = "none"
                continue
            if attempt < 2:
                time.sleep(1.5 * (2**attempt))
    assert last_exc is not None
    raise last_exc


def _is_match(gt_bucket: str, pred: str | None) -> bool:
    if not pred:
        return False
    if gt_bucket == "MANUAL_TRIM":
        return pred == "CLEAN"
    return pred == gt_bucket


def _summarize(results: list[dict[str, Any]], *, model: str, quality: str, elapsed: float) -> dict[str, Any]:
    n = len(results)
    vid_exact = sum(1 for r in results if _is_match(r["gt_bucket"], r["video_verdict"]))
    st_exact = sum(1 for r in results if _is_match(r["gt_bucket"], r.get("five_still_verdict")))

    clean_manual = [r for r in results if r["gt_bucket"] in ("CLEAN", "MANUAL_TRIM")]
    vid_false_cs = sum(1 for r in clean_manual if r["video_verdict"] == "CUT_SHORT")
    st_false_cs = sum(1 for r in clean_manual if r.get("five_still_verdict") == "CUT_SHORT")

    tl = [r for r in results if r["gt_bucket"] == "TRIM_LOOSE"]
    vid_tl_hit = sum(1 for r in tl if r["video_verdict"] == "TRIM_LOOSE")
    st_tl_hit = sum(1 for r in tl if r.get("five_still_verdict") == "TRIM_LOOSE")

    s_errs = [float(r["start_err_sec"]) for r in results if "start_err_sec" in r]
    e_errs = [float(r["end_err_sec"]) for r in results if "end_err_sec" in r]
    r_errs = [float(r["rep_err"]) for r in results if "rep_err" in r]
    avg_kb = round(sum(float(r["video_kb"]) for r in results) / max(1, n), 1)
    rear_delt = next((r for r in results if r["file_name"] == "Rear_Delt_Fly_200201_3faded.mp4"), None)

    return {
        "model": model,
        "quality": quality,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "elapsed_sec": round(elapsed, 1),
        "n": n,
        "avg_video_kb": avg_kb,
        "five_still_exact": f"{st_exact}/{n}",
        "video_exact": f"{vid_exact}/{n}",
        "five_still_false_cut_short_on_clean_manual": f"{st_false_cs}/{len(clean_manual)}",
        "video_false_cut_short_on_clean_manual": f"{vid_false_cs}/{len(clean_manual)}",
        "five_still_trim_loose_caught": f"{st_tl_hit}/{len(tl)}",
        "video_trim_loose_caught": f"{vid_tl_hit}/{len(tl)}",
        "start_mae_sec": round(sum(s_errs) / len(s_errs), 2) if s_errs else None,
        "end_mae_sec": round(sum(e_errs) / len(e_errs), 2) if e_errs else None,
        "rep_mae": round(sum(r_errs) / len(r_errs), 2) if r_errs else None,
        "rear_delt_537s": {
            "five_still": rear_delt.get("five_still_verdict") if rear_delt else None,
            "video": rear_delt.get("video_verdict") if rear_delt else None,
            "set_count": rear_delt.get("set_count") if rear_delt else None,
            "reason": rear_delt.get("reason") if rear_delt else None,
        } if rear_delt else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Gemini native video referee")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--pilot", action="store_true", help="Run 15-clip stratified pilot")
    group.add_argument("--date", help="Evaluate all human-reviewed GT clips from YYYY-MM-DD")
    parser.add_argument("--quality", choices=("360p2", "720p4"), default="720p4")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--thinking", choices=("high", "medium", "low", "minimal", "off"), default="high")
    args = parser.parse_args()

    from google import genai  # type: ignore

    client = genai.Client(api_key=gvt.resolve_gemini_api_key(args.root))
    clips = select_pilot_clips(args.root) if args.pilot else select_date_clips(args.root, args.date)
    if not clips:
        print("[video-ref] ERROR: no eligible clips found")
        return 1
    model_slug = re.sub(r"[^a-z0-9._-]+", "-", args.model.lower()).strip("-")
    print(
        f"[video-ref] model={args.model} thinking={args.thinking} quality={args.quality} "
        f"clips={len(clips)} buckets={dict(Counter(c['gt_bucket'] for c in clips))}"
    )

    t0 = time.time()
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="armory_vidref_") as td:
        temp_dir = Path(td)
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futs = [
                pool.submit(
                    call_video_referee,
                    client,
                    args.model,
                    c,
                    temp_dir,
                    quality=args.quality,
                    thinking=args.thinking,
                )
                for c in clips
            ]
            for i, fut in enumerate(concurrent.futures.as_completed(futs), 1):
                r = fut.result()
                results.append(r)
                print(
                    f"[video-ref] {i}/{len(clips)} {r['file_name']} ({r['gt_bucket']}) -> "
                    f"{r['video_verdict']} (sets={r['set_count']}, {r['start_sec']}..{r['end_sec']}s, "
                    f"reps={r['estimated_reps']}/{r['logged_reps']}, mv={r.get('model_version')}, {r['video_kb']} KB)"
                )

    results.sort(key=lambda r: (r["gt_bucket"], r["date"], r["file_name"]))
    summary = _summarize(results, model=args.model, quality=args.quality, elapsed=time.time() - t0)
    summary["thinking"] = args.thinking
    summary["model_versions"] = sorted({str(r.get("model_version") or "") for r in results if r.get("model_version")})
    summary["clamped_count"] = sum(1 for r in results if r.get("raw_end_clamped"))

    audits_dir = args.root / "audits"
    if args.pilot:
        base_name = f"gemini_video_referee_{args.quality}_{model_slug}_pilot"
    else:
        base_name = f"gemini_video_referee_{args.quality}_{model_slug}_{args.date}"
    out_json = audits_dir / f"{base_name}.json"
    out_md = audits_dir / f"{base_name}_report.md"
    out_json.write_text(json.dumps({"summary": summary, "results": results}, indent=2), encoding="utf-8")

    # Build 3-way table when comparing 720p4 pilot vs saved 360p2 pilot
    prev_360: dict[str, Any] | None = None
    prev_360_path = audits_dir / "gemini_video_referee_pilot.json"
    if args.pilot and args.quality == "720p4" and prev_360_path.exists():
        prev_360 = json.loads(prev_360_path.read_text(encoding="utf-8")).get("summary")

    lines = [
        f"# Gemini Video Referee Report ({base_name})",
        "",
        f"- **Model:** `{args.model}` | **Quality:** `{args.quality}` | **Clips:** `{summary['n']}` | **Avg size:** `{summary['avg_video_kb']} KB` | **Elapsed:** `{summary['elapsed_sec']} s`",
        "",
    ]
    if prev_360 is not None:
        lines.extend(
            [
                "| Check | 5 Stills | 360p @ 2 fps | 720p @ 4 fps HIGH |",
                "| --- | --- | --- | --- |",
                f"| Exact match vs GT | {summary['five_still_exact']} | {prev_360.get('video_exact')} | **{summary['video_exact']}** |",
                f"| False `CUT_SHORT` on Clean/Manual | {summary['five_still_false_cut_short_on_clean_manual']} | {prev_360.get('video_false_cut_short_on_clean_manual')} | **{summary['video_false_cut_short_on_clean_manual']}** |",
                f"| Real `TRIM_LOOSE` caught | {summary['five_still_trim_loose_caught']} | {prev_360.get('video_trim_loose_caught')} | **{summary['video_trim_loose_caught']}** |",
                f"| Avg start / end time error | — | {prev_360.get('start_mae_sec')}s / {prev_360.get('end_mae_sec')}s | **{summary['start_mae_sec']}s / {summary['end_mae_sec']}s** |",
                f"| Avg rep error | — | — | **{summary['rep_mae']}** |",
                f"| Avg compressed clip size | — | {prev_360.get('avg_video_kb')} KB | **{summary['avg_video_kb']} KB** |",
                "",
            ]
        )
    else:
        lines.extend(
            [
                f"- **Exact match:** `{summary['video_exact']}` | **Start MAE:** `{summary['start_mae_sec']} s` | **End MAE:** `{summary['end_mae_sec']} s` | **Rep MAE:** `{summary['rep_mae']}`",
                "",
            ]
        )

    lines.extend(["## Per-Clip Results", "", "| Clip | Bucket | Your Trim | Video Trim | Reps | Verdict |", "| --- | --- | --- | --- | --- | --- |"])
    for r in results:
        yt = f"{r['gt_trim_start']}–{r['gt_trim_end']}s" if r.get("gt_trim_start") is not None else "—"
        vt = f"{r['start_sec']}–{r['end_sec']}s" if r.get("start_sec") is not None else "—"
        rp = f"{r['estimated_reps']}/{r['logged_reps']}" if r.get("estimated_reps") is not None else f"—/{r['logged_reps']}"
        lines.append(f"| {r['date']} {r['ex_name']} | `{r['gt_bucket']}` | {yt} | {vt} | {rp} | `{r['video_verdict']}` |")
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("[video-ref] SUMMARY:", json.dumps(summary, indent=2))
    print(f"[video-ref] Wrote {out_json} and {out_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
