"""Low-res 360p @ 2 fps native video referee pilot (vs. 5-still baseline).

Compresses clips via ``ffmpeg`` into compact H.264 MP4s (``360p``, ``2 fps``
for clips ``<= 90 s``, ``0.5 fps`` for longer clips so even 9-min videos stay
small and avoid skipping whole sets), sends raw video bytes to
``gemini-3.5-flash``, and scores head-to-head against the existing 5-still
results in ``S:\\ArmoryCam\\audits\\gemini_vision_triage.jsonl``.

Usage:
    python server/armory_cam/gemini_video_referee.py --pilot
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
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
DEFAULT_MODEL = "gemini-3.5-flash"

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

SYSTEM_INSTRUCTIONS = """You are reviewing a low-resolution video clip of a single gym workout recording.
Watch the full motion from start (0.0s) to finish and classify what is in the video:

- CLEAN: One complete exercise set. NOTE: A tightly trimmed clip that starts ~0.5-1.5 seconds before the first rep/unrack and ends ~0.5-1.5 seconds after the last rep/rack IS CLEAN — do NOT call it CUT_SHORT just because there is no long idle lead-in or walk-away.
- TRIM_LOOSE: One complete set, PLUS substantial extra idle time (4+ seconds of empty room, walking in/out, resting, or unloading) before the set starts or after it finishes.
- CUT_SHORT: The first rep is clearly already missed/mid-set at 0.0s, OR the video abruptly cuts off while the lifter is still doing active reps before finishing.
- MULTI_SET: More than one separate full exercise set separated by a rest break is recorded inside this single video.
- NOT_A_LIFT: No actual exercise set happens anywhere in the video (only empty gym, walking around, sitting/resting, adjusting gear, or glitch video < 2s).
- NEEDS_HUMAN_REVIEW: Truly unclear even with full video motion.

Provide `set_count` (0 for NOT_A_LIFT, 1 for normal set, 2+ for MULTI_SET), `start_sec` and `end_sec` of the main active set (null if NOT_A_LIFT), and `estimated_reps` if countable (null if unclear/NOT_A_LIFT). Keep `reason` <= 160 chars."""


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


def compress_to_lowres_mp4(src: Path, dst: Path, dur_sec: float) -> tuple[bytes, float]:
    """Transcode video to compact 360p H.264 MP4 (2 fps <= 90s, 0.5 fps > 90s)."""
    target_fps = 2.0 if dur_sec <= 90.0 else 0.5
    cmd = [
        resolve_ffmpeg(),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(src),
        "-vf",
        f"fps={target_fps},scale=-2:360",
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "30",
        "-pix_fmt",
        "yuv420p",
        "-an",
        "-movflags",
        "+faststart",
        str(dst),
    ]
    subprocess.run(cmd, check=True)
    return dst.read_bytes(), target_fps


def select_pilot_clips(root: Path) -> list[dict[str, Any]]:
    """Select 15 stratified clips for head-to-head 5-stills vs. low-res video comparison."""
    gt_by_file = etd.load_ground_truth_by_file(root)
    mp4s = {p.name: p for p in (root / "clips").rglob("*.mp4") if ".trash" not in p.parts}
    index_rows = {}
    idx_path = root / "clips" / "index.jsonl"
    if idx_path.exists():
        for ln in idx_path.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                r = json.loads(ln)
                if r.get("fileName"):
                    index_rows[str(r["fileName"])] = r

    five_still = {}
    triage_path = root / "audits" / "gemini_vision_triage.jsonl"
    if triage_path.exists():
        for ln in triage_path.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                r = json.loads(ln)
                five_still[str(r["file_name"])] = r

    picks: list[dict[str, Any]] = []
    used: set[str] = set()

    def _add(fn: str, bucket: str) -> bool:
        if fn in used or fn not in mp4s:
            return False
        p = mp4s[fn]
        dur = probe_duration(p)
        if dur < 1.0:
            return False
        gt = gt_by_file.get(fn)
        meta = index_rows.get(fn, {})
        fs = five_still.get(fn, {})
        used.add(fn)
        picks.append(
            {
                "file_name": fn,
                "mp4_path": str(p),
                "date": str((gt or {}).get("date") or p.parent.name),
                "ex_name": str((gt or {}).get("exName") or meta.get("exName") or fs.get("ex_name") or fn),
                "camera": str(meta.get("camera") or fs.get("camera") or "unknown"),
                "duration_sec": round(dur, 2),
                "logged_reps": (gt or {}).get("groundTruthReps") or (gt or {}).get("loggedReps") or meta.get("loggedReps"),
                "gt_bucket": bucket,
                "gt_trim_start": (gt or {}).get("trimStartSec"),
                "gt_trim_end": (gt or {}).get("trimEndSec"),
                "gt_orig_dur": (gt or {}).get("origDurSec"),
                "five_still_verdict": fs.get("verdict"),
                "five_still_reason": fs.get("reason"),
            }
        )
        return True

    # 1. Smoking-gun 9-min Rear Delt Fly (3 real sets!)
    _add("Rear_Delt_Fly_200201_3faded.mp4", "MULTI_SET")

    # 2. 3 human CLEAN clips (prefer ones 5 stills wrongly called CUT_SHORT)
    clean_cands = []
    for fn, gt in sorted(gt_by_file.items()):
        if fn not in mp4s or str(gt.get("source") or "") == "auto_verified":
            continue
        lbl = gvt._gt_expected_label(gt)
        if lbl == "CLEAN":
            wrong_cs = (five_still.get(fn, {}).get("verdict") == "CUT_SHORT")
            clean_cands.append((not wrong_cs, fn))
    for _, fn in sorted(clean_cands):
        if sum(1 for x in picks if x["gt_bucket"] == "CLEAN") >= 3:
            break
        _add(fn, "CLEAN")

    # 3. 2 MANUAL_TRIM clips (prefer ones 5 stills wrongly called CUT_SHORT)
    mt_cands = []
    for fn, gt in sorted(gt_by_file.items()):
        if fn not in mp4s:
            continue
        if str(gt.get("autoStatus") or "").upper() == "MANUAL_TRIM":
            wrong_cs = (five_still.get(fn, {}).get("verdict") == "CUT_SHORT")
            mt_cands.append((not wrong_cs, fn))
    for _, fn in sorted(mt_cands):
        if sum(1 for x in picks if x["gt_bucket"] == "MANUAL_TRIM") >= 2:
            break
        _add(fn, "MANUAL_TRIM")

    # 4. 3 real TRIM_LOOSE clips (>= 4s margin, prefer ones 5 stills missed as CLEAN)
    tl_cands = []
    for fn, gt in sorted(gt_by_file.items()):
        if fn not in mp4s:
            continue
        if gvt._gt_expected_label(gt) != "TRIM_LOOSE":
            continue
        ts, te, od = gt.get("trimStartSec"), gt.get("trimEndSec"), gt.get("origDurSec")
        if ts is None or te is None or od is None:
            continue
        dur = probe_duration(mp4s[fn])
        if abs(float(od) - dur) > 1.0:
            continue
        margin = max(float(ts), float(od) - float(te))
        if margin < 4.0:
            continue
        missed = (five_still.get(fn, {}).get("verdict") == "CLEAN")
        tl_cands.append((not missed, -margin, fn))
    for _, _, fn in sorted(tl_cands):
        if sum(1 for x in picks if x["gt_bucket"] == "TRIM_LOOSE") >= 3:
            break
        _add(fn, "TRIM_LOOSE")

    # 5. 3 real CUT_SHORT clips (prefer GT cut-off + Dec 16 horizontal cut-off)
    for fn in ("Chest_Fly_Machine_195635_beabfc.mp4", "Rear_Delt_Fly_203619_5415be.mp4"):
        _add(fn, "CUT_SHORT")
    for fn, gt in sorted(gt_by_file.items()):
        if sum(1 for x in picks if x["gt_bucket"] == "CUT_SHORT") >= 3:
            break
        if fn in mp4s and gvt._gt_expected_label(gt) == "CUT_SHORT":
            _add(fn, "CUT_SHORT")

    # 6. 3 NOT_A_LIFT clips (1 GT confirmed + 2 verified walking/empty)
    for fn in (
        "Barbell_Bench_Press_173352_c5be3f.mp4",
        "Standing_Calf_Raise_185907_83c6b8.mp4",
        "Upper_2_190623_13ce56.mp4",
    ):
        _add(fn, "NOT_A_LIFT")

    return picks


def call_video_referee(
    client: Any,
    model_name: str,
    clip: dict[str, Any],
    temp_dir: Path,
) -> dict[str, Any]:
    from google.genai import types  # type: ignore

    src = Path(clip["mp4_path"])
    dst = temp_dir / f"{src.stem}_360p.mp4"
    mp4_bytes, used_fps = compress_to_lowres_mp4(src, dst, float(clip["duration_sec"]))

    # Attach VideoMetadata(fps=...) when supported by installed google-genai SDK
    part_kwargs: dict[str, Any] = {"data": mp4_bytes, "mime_type": "video/mp4"}
    if hasattr(types, "VideoMetadata"):
        try:
            vm = types.VideoMetadata(fps=used_fps)
            part = types.Part(
                inline_data=types.Blob(data=mp4_bytes, mime_type="video/mp4"),
                video_metadata=vm,
            )
        except Exception:
            part = types.Part.from_bytes(**part_kwargs)
    else:
        part = types.Part.from_bytes(**part_kwargs)

    reps_s = f"{clip['logged_reps']}" if clip.get("logged_reps") is not None else "unknown"
    prompt = (
        f"Exercise: {clip['ex_name']}\n"
        f"Camera: {clip['camera']}\n"
        f"Video duration: {clip['duration_sec']:.1f}s (sampled at {used_fps:g} fps)\n"
        f"Logged reps: {reps_s}\n"
        "Watch the entire clip from 0.0s to the end and classify it."
    )
    cfg = types.GenerateContentConfig(
        system_instruction=SYSTEM_INSTRUCTIONS,
        temperature=0.0,
        response_mime_type="application/json",
        response_schema=RESPONSE_SCHEMA,
    )

    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=[part, prompt],
                config=cfg,
            )
            data = json.loads((resp.text or "").strip())
            verdict = str(data.get("verdict") or "NEEDS_HUMAN_REVIEW").upper().strip()
            if verdict not in VALID_VERDICTS:
                verdict = "NEEDS_HUMAN_REVIEW"
            out = {
                **clip,
                "video_kb": round(len(mp4_bytes) / 1024.0, 1),
                "sampled_fps": used_fps,
                "video_verdict": verdict,
                "set_count": int(data.get("set_count") or 0),
                "start_sec": data.get("start_sec"),
                "end_sec": data.get("end_sec"),
                "estimated_reps": data.get("estimated_reps"),
                "confidence": round(max(0.0, min(1.0, float(data.get("confidence") or 0.0))), 3),
                "reason": str(data.get("reason") or "").replace("\n", " ").strip()[:160],
            }
            # Compute start/end error when GT bounds are valid and non-stale
            ts, te, od = clip.get("gt_trim_start"), clip.get("gt_trim_end"), clip.get("gt_orig_dur")
            if (
                ts is not None
                and te is not None
                and od is not None
                and abs(float(od) - float(clip["duration_sec"])) <= 1.0
                and out["start_sec"] is not None
                and out["end_sec"] is not None
            ):
                out["start_err_sec"] = round(abs(float(out["start_sec"]) - float(ts)), 2)
                out["end_err_sec"] = round(abs(float(out["end_sec"]) - float(te)), 2)
            return out
        except Exception as exc:
            last_exc = exc
            msg = str(exc).upper()
            if "402" in msg or "RESOURCE_EXHAUSTED" in msg or "429" in msg:
                raise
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


def main() -> int:
    parser = argparse.ArgumentParser(description="Low-res 360p @ 2 fps Gemini native video referee pilot")
    parser.add_argument("--pilot", action="store_true", required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    from google import genai  # type: ignore

    client = genai.Client(api_key=gvt.resolve_gemini_api_key(args.root))
    clips = select_pilot_clips(args.root)
    print(f"[video-ref] Selected {len(clips)} pilot clips: {dict(Counter(c['gt_bucket'] for c in clips))}")

    t0 = time.time()
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="armory_vidref_") as td:
        temp_dir = Path(td)
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futs = [pool.submit(call_video_referee, client, args.model, c, temp_dir) for c in clips]
            for i, fut in enumerate(concurrent.futures.as_completed(futs), 1):
                r = fut.result()
                results.append(r)
                print(
                    f"[video-ref] {i}/{len(clips)} {r['file_name']} ({r['gt_bucket']}) | "
                    f"5still={r['five_still_verdict']} -> video={r['video_verdict']} "
                    f"(sets={r['set_count']}, {r['start_sec']}..{r['end_sec']}s, {r['video_kb']} KB)"
                )

    results.sort(key=lambda r: (r["gt_bucket"], r["date"], r["file_name"]))

    n = len(results)
    vid_exact = sum(1 for r in results if _is_match(r["gt_bucket"], r["video_verdict"]))
    st_exact = sum(1 for r in results if _is_match(r["gt_bucket"], r["five_still_verdict"]))

    clean_manual = [r for r in results if r["gt_bucket"] in ("CLEAN", "MANUAL_TRIM")]
    vid_false_cs = sum(1 for r in clean_manual if r["video_verdict"] == "CUT_SHORT")
    st_false_cs = sum(1 for r in clean_manual if r["five_still_verdict"] == "CUT_SHORT")

    tl = [r for r in results if r["gt_bucket"] == "TRIM_LOOSE"]
    vid_tl_hit = sum(1 for r in tl if r["video_verdict"] == "TRIM_LOOSE")
    st_tl_hit = sum(1 for r in tl if r["five_still_verdict"] == "TRIM_LOOSE")

    s_errs = [r["start_err_sec"] for r in results if "start_err_sec" in r]
    e_errs = [r["end_err_sec"] for r in results if "end_err_sec" in r]
    avg_kb = round(sum(r["video_kb"] for r in results) / max(1, n), 1)
    rear_delt = next((r for r in results if r["file_name"] == "Rear_Delt_Fly_200201_3faded.mp4"), None)

    summary = {
        "model": args.model,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "elapsed_sec": round(time.time() - t0, 1),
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
        "rear_delt_537s": {
            "five_still": rear_delt["five_still_verdict"] if rear_delt else None,
            "video": rear_delt["video_verdict"] if rear_delt else None,
            "set_count": rear_delt["set_count"] if rear_delt else None,
            "reason": rear_delt["reason"] if rear_delt else None,
        },
    }

    out_json = args.root / "audits" / "gemini_video_referee_pilot.json"
    out_md = args.root / "audits" / "gemini_video_referee_pilot_report.md"
    out_json.write_text(json.dumps({"summary": summary, "results": results}, indent=2), encoding="utf-8")

    lines = [
        "# Low-Res Video Referee Pilot (`360p @ 2 fps` vs. 5 Stills)",
        "",
        f"- **Model:** `{args.model}` | **Clips:** `{n}` | **Avg compressed size:** `{avg_kb} KB` | **Elapsed:** `{summary['elapsed_sec']} s`",
        "",
        "| Check | 5 Stills | 360p Video |",
        "| --- | --- | --- |",
        f"| Exact match vs GT | {summary['five_still_exact']} | **{summary['video_exact']}** |",
        f"| False `CUT_SHORT` on Clean/Manual | {summary['five_still_false_cut_short_on_clean_manual']} | **{summary['video_false_cut_short_on_clean_manual']}** |",
        f"| Real `TRIM_LOOSE` caught | {summary['five_still_trim_loose_caught']} | **{summary['video_trim_loose_caught']}** |",
        f"| 9-min Rear Delt Fly (3 real sets) | {summary['rear_delt_537s']['five_still']} | **{summary['rear_delt_537s']['video']}** ({summary['rear_delt_537s']['set_count']} sets) |",
        f"| Avg start / end time error | — | {summary['start_mae_sec']}s / {summary['end_mae_sec']}s |",
        "",
        "## Per-Clip Comparison",
        "",
        "| Clip | Bucket | 5 Stills | 360p Video | Span / Sets | KB |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        lines.append(
            f"| {r['date']} {r['ex_name']} | `{r['gt_bucket']}` | `{r['five_still_verdict']}` | "
            f"`{r['video_verdict']}` | {r['start_sec']}–{r['end_sec']}s ({r['set_count']}) | {r['video_kb']} |"
        )
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("[video-ref] SUMMARY:", json.dumps(summary, indent=2))
    print(f"[video-ref] Wrote {out_json} and {out_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
