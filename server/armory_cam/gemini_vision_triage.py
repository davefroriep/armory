"""Gemini Vision 5-frame proof-strip triage for ArmoryCam clips.

Builds clean, zero-leakage 5-frame contact sheets (no old-detector banners or
colored status borders), calls ``gemini-2.5-flash`` with strict JSON schema
output, checkpoints every clip to ``S:\\ArmoryCam\\audits\\gemini_vision_triage.jsonl``,
and produces agreement metrics against ``ground_truth_index.json``.

Usage:
    python server/armory_cam/gemini_vision_triage.py --pilot
    python server/armory_cam/gemini_vision_triage.py --all
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import sys
import threading
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

DEFAULT_ROOT = Path(r"S:\ArmoryCam")
DEFAULT_MODEL = "gemini-flash-latest"
SAMPLE_FRACS = (0.05, 0.25, 0.50, 0.75, 0.94)
TILE_HEIGHT = 240
DIVIDER_PX = 2
MAX_WORKERS = 6
CONSECUTIVE_QUOTA_ABORT = 4

VALID_VERDICTS = (
    "CLEAN",
    "TRIM_LOOSE",
    "CUT_SHORT",
    "NOT_A_LIFT",
    "NEEDS_HUMAN_REVIEW",
)
VALID_START_ISSUES = ("ok", "too_early_walkin", "cut_off", "unclear")
VALID_END_ISSUES = ("ok", "too_late_walkout", "cut_off", "unclear")

TRIAGE_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": list(VALID_VERDICTS)},
        "confidence": {"type": "number"},
        "start_issue": {"type": "string", "enum": list(VALID_START_ISSUES)},
        "end_issue": {"type": "string", "enum": list(VALID_END_ISSUES)},
        "person_lifting_in_middle": {"type": "boolean"},
        "reason": {"type": "string"},
    },
    "required": [
        "verdict",
        "confidence",
        "start_issue",
        "end_issue",
        "person_lifting_in_middle",
        "reason",
    ],
}

SYSTEM_INSTRUCTIONS = """You are reviewing a 5-frame horizontal contact sheet sampled across a single gym exercise clip at 5%, 25%, 50%, 75%, and 94% of the video duration. Timestamps appear in the top-left of each tile.

Classify the clip trimming quality using ONLY what is visible in the 5 frames and the provided exercise metadata:
- CLEAN: A person is actively setting up/lifting during the middle frames (25%-75%), and the first (5%) and last (94%) frames are reasonably close to the start/end of the set (no long empty room, no obvious walking far away).
- TRIM_LOOSE: A real lift is visible in the middle, but the first frame (5%) or last frame (94%) shows substantial extra idle time, empty rack, walking in/out, racking/unloading, or resting far from the lift.
- CUT_SHORT: The first frame (5%) appears already deep mid-rep or mid-set with missing setup, OR the last frame (94%) cuts off mid-rep before finishing/re-racking.
- NOT_A_LIFT: No lift is actually happening (empty gym, only walking around, equipment adjustment, bad/corrupted video, or clearly wrong non-lifting footage).
- NEEDS_HUMAN_REVIEW: Five still frames are genuinely ambiguous (occluded lifter, dark/blurry frame, unsure if the movement is a set or rest).

Return strictly JSON matching the schema. Keep `reason` concise (<= 140 chars)."""


@dataclass
class ClipTarget:
    clip_id: str
    file_name: str
    date: str
    ex_name: str
    ex_id: str
    camera: str
    duration_sec: float | None
    logged_reps: float | None
    mp4_path: Path | None
    strip_path: Path | None
    source_kind: str  # "mp4" or "strip_only"


def resolve_gemini_api_key(root: Path = DEFAULT_ROOT) -> str:
    """Resolve Gemini API key from env or S:\\ArmoryCam\\tts_secrets.json without logging it.

    Checks ``GEMINI_API_KEY`` / ``GOOGLE_API_KEY`` first, then prefers
    ``exerciseAnalyzerGeminiKey`` over the legacy ``geminiKey`` field.
    """
    for env_name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        val = (os.environ.get(env_name) or "").strip()
        if val:
            return val
    sec_path = root / "tts_secrets.json"
    if sec_path.exists():
        data = json.loads(sec_path.read_text(encoding="utf-8"))
        for field in ("exerciseAnalyzerGeminiKey", "geminiKey"):
            val = str(data.get(field) or "").strip()
            if val:
                return val
    raise RuntimeError(f"Gemini API key not found in env or {sec_path}")


def _gt_row_priority(row: dict[str, Any]) -> tuple[int, str]:
    """Priority rank for duplicate filename entries: human review (3) > manual_trim (2) > auto_verified (1)."""
    source = str(row.get("source") or "").lower()
    auto_status = str(row.get("autoStatus") or "").upper()
    if source == "auto_verified":
        rank = 1
    elif source == "manual_trim" or auto_status == "MANUAL_TRIM":
        rank = 2
    else:
        rank = 3
    return (rank, str(row.get("updatedAt") or ""))


def _load_ground_truth_by_file(root: Path) -> dict[str, dict[str, Any]]:
    gt_path = root / "audits" / "ground_truth_index.json"
    if not gt_path.exists():
        return {}
    raw = json.loads(gt_path.read_text(encoding="utf-8"))
    out: dict[str, dict[str, Any]] = {}
    if isinstance(raw, dict):
        for val in raw.values():
            if not isinstance(val, dict) or not val.get("fileName"):
                continue
            fn = str(val["fileName"])
            prev = out.get(fn)
            if prev is None or _gt_row_priority(val) > _gt_row_priority(prev):
                out[fn] = val
    return out


def _gt_expected_label(gt_row: dict[str, Any]) -> str | None:
    """Map a ground_truth_index row to a coarse comparison bucket."""
    auto_status = str(gt_row.get("autoStatus") or "").upper()
    verdicts = [str(v).lower() for v in (gt_row.get("verdicts") or [])]
    notes = str(gt_row.get("notes") or "").lower()
    if "not_a_lift" in verdicts or "bad video" in notes or "non lift" in notes:
        return "NOT_A_LIFT"
    if auto_status == "CUT_SHORT" or "start_cut_off" in verdicts or "end_cut_off" in verdicts:
        return "CUT_SHORT"
    if auto_status == "TRIM_LOOSE" or "start_early" in verdicts or "end_late" in verdicts:
        return "TRIM_LOOSE"
    if auto_status == "OK" and ("clean" in verdicts or not verdicts):
        return "CLEAN"
    if auto_status == "MANUAL_TRIM":
        return "MANUAL_TRIM"
    if auto_status == "BOGUS_NON_LIFT":
        return "BOGUS_NON_LIFT"
    return None


def _date_from_path_or_row(row: dict[str, Any], mp4_path: Path | None) -> str:
    if row.get("date"):
        return str(row["date"])
    if mp4_path is not None:
        m = re.match(r"^\d{4}-\d{2}-\d{2}$", mp4_path.parent.name)
        if m:
            return mp4_path.parent.name
    return ""


def build_clip_targets(root: Path = DEFAULT_ROOT) -> list[ClipTarget]:
    """Build unified target list: all local index.jsonl clips + strip-only historical JPGs."""
    clips_root = root / "clips"
    proofs_dir = root / "audits" / "clip_proofs"

    mp4_by_name: dict[str, Path] = {}
    if clips_root.exists():
        for p in clips_root.rglob("*.mp4"):
            if ".trash" in p.parts:
                continue
            mp4_by_name[p.name] = p

    strip_by_stem: dict[str, tuple[str, Path]] = {}
    if proofs_dir.exists():
        for p in sorted(proofs_dir.glob("*.jpg")):
            if p.stem.endswith("_poster"):
                continue
            m = re.match(r"^(\d{4}-\d{2}-\d{2})_(.+)$", p.stem)
            if m:
                strip_by_stem[m.group(2) + ".mp4"] = (m.group(1), p)
            else:
                strip_by_stem[p.stem + ".mp4"] = ("", p)

    targets: list[ClipTarget] = []
    seen_files: set[str] = set()

    idx_path = clips_root / "index.jsonl"
    if idx_path.exists():
        for ln in idx_path.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            row = json.loads(ln)
            fn = str(row.get("fileName") or "").strip()
            if not fn or fn in seen_files:
                continue
            mp4_path = mp4_by_name.get(fn)
            if mp4_path is None:
                continue
            seen_files.add(fn)
            date_s = _date_from_path_or_row(row, mp4_path)
            strip_entry = strip_by_stem.get(fn)
            targets.append(
                ClipTarget(
                    clip_id=f"{date_s}:{fn}" if date_s else fn,
                    file_name=fn,
                    date=date_s,
                    ex_name=str(row.get("exName") or row.get("exId") or fn),
                    ex_id=str(row.get("exId") or ""),
                    camera=str(row.get("camera") or "unknown"),
                    duration_sec=float(row["durationSec"]) if row.get("durationSec") is not None else None,
                    logged_reps=float(row["loggedReps"]) if row.get("loggedReps") is not None else None,
                    mp4_path=mp4_path,
                    strip_path=strip_entry[1] if strip_entry else None,
                    source_kind="mp4",
                )
            )

    # Include any strip-only historical clips whose mp4 is no longer local
    for fn, (date_s, spath) in sorted(strip_by_stem.items()):
        if fn in seen_files:
            continue
        seen_files.add(fn)
        pretty_name = re.sub(r"_\d{6}_[0-9a-f]{6}\.mp4$", "", fn).replace("_", " ")
        targets.append(
            ClipTarget(
                clip_id=f"{date_s}:{fn}" if date_s else fn,
                file_name=fn,
                date=date_s,
                ex_name=pretty_name,
                ex_id="",
                camera="unknown",
                duration_sec=None,
                logged_reps=None,
                mp4_path=None,
                strip_path=spath,
                source_kind="strip_only",
            )
        )

    targets.sort(key=lambda t: (t.date, t.file_name))
    return targets


def select_pilot_targets(
    targets: list[ClipTarget],
    gt_by_file: dict[str, dict[str, Any]],
) -> list[ClipTarget]:
    """Select 12 stratified GT clips: 4 OK/CLEAN, 3 TRIM_LOOSE, 2 CUT_SHORT, 3 NOT_A_LIFT."""
    quotas = {
        "CLEAN": 4,
        "TRIM_LOOSE": 3,
        "CUT_SHORT": 2,
        "NOT_A_LIFT": 3,
    }
    picked: dict[str, list[ClipTarget]] = {k: [] for k in quotas}
    for t in targets:
        if t.mp4_path is None:
            continue
        gt_row = gt_by_file.get(t.file_name)
        if not gt_row:
            continue
        bucket = _gt_expected_label(gt_row)
        if bucket in picked and len(picked[bucket]) < quotas[bucket]:
            # Prefer clips that have explicit trim margins for TRIM_LOOSE/CUT_SHORT
            if bucket == "TRIM_LOOSE":
                ts = gt_row.get("trimStartSec")
                te = gt_row.get("trimEndSec")
                od = gt_row.get("origDurSec")
                if ts is not None and te is not None and od is not None:
                    if float(ts) < 2.0 and (float(od) - float(te)) < 2.0:
                        continue
            picked[bucket].append(t)

    # Top up TRIM_LOOSE if strict margin filter left fewer than quota
    if len(picked["TRIM_LOOSE"]) < quotas["TRIM_LOOSE"]:
        used = {x.file_name for lst in picked.values() for x in lst}
        for t in targets:
            if t.mp4_path is None or t.file_name in used:
                continue
            gt_row = gt_by_file.get(t.file_name)
            if gt_row and _gt_expected_label(gt_row) == "TRIM_LOOSE":
                picked["TRIM_LOOSE"].append(t)
                if len(picked["TRIM_LOOSE"]) >= quotas["TRIM_LOOSE"]:
                    break

    out: list[ClipTarget] = []
    for k in ("CLEAN", "TRIM_LOOSE", "CUT_SHORT", "NOT_A_LIFT"):
        out.extend(picked[k])
    return out


def render_clean_strip_jpeg(video_path: Path) -> tuple[bytes, float]:
    """Render neutral 5-frame horizontal contact sheet in memory with zero status leakage."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video: {video_path}")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
        if fps <= 1.0 or fps > 120.0:
            fps = 24.0
        nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        dur = (nf / fps) if nf > 0 else 0.0
        if nf < 5 or dur <= 0.3:
            raise RuntimeError(f"Video too short/invalid: {video_path} (nf={nf}, dur={dur:.2f}s)")

        tiles: list[np.ndarray] = []
        for frac in SAMPLE_FRACS:
            fi = min(max(0, int(round(frac * (nf - 1)))), nf - 1)
            cap.set(cv2.CAP_PROP_POS_FRAMES, fi)
            ok, fr = cap.read()
            if not ok or fr is None:
                continue
            h, w = fr.shape[:2]
            tw = max(140, int(round(TILE_HEIGHT * w / max(1, h))))
            tile = cv2.resize(fr, (tw, TILE_HEIGHT), interpolation=cv2.INTER_AREA)
            t_s = fi / fps
            # Neutral dark pill + white timestamp only (zero status color leakage)
            label = f"{t_s:.1f}s"
            cv2.rectangle(tile, (4, 4), (72, 26), (18, 18, 18), -1)
            cv2.putText(
                tile,
                label,
                (8, 21),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (245, 245, 245),
                1,
                cv2.LINE_AA,
            )
            tiles.append(tile)
        if len(tiles) < 3:
            raise RuntimeError(f"Only decoded {len(tiles)} frames from {video_path}")

        div = np.full((TILE_HEIGHT, DIVIDER_PX, 3), 24, dtype=np.uint8)
        parts: list[np.ndarray] = []
        for idx, tile in enumerate(tiles):
            if idx > 0:
                parts.append(div)
            parts.append(tile)
        sheet = np.hstack(parts)
        ok_enc, buf = cv2.imencode(".jpg", sheet, [int(cv2.IMWRITE_JPEG_QUALITY), 84])
        if not ok_enc:
            raise RuntimeError(f"JPEG encode failed for {video_path}")
        return buf.tobytes(), float(dur)
    finally:
        cap.release()


def crop_existing_strip_jpeg(strip_path: Path) -> bytes:
    """Strip the old 34px banner and colored 4px border from legacy clip_proofs JPGs."""
    img = cv2.imread(str(strip_path))
    if img is None:
        raise RuntimeError(f"Could not read strip image: {strip_path}")
    h, w = img.shape[:2]
    y0 = min(38, max(0, h // 6))
    y1 = max(y0 + 20, h - 4)
    x0 = 4 if w > 20 else 0
    x1 = max(x0 + 20, w - 4)
    cropped = img[y0:y1, x0:x1]
    ok_enc, buf = cv2.imencode(".jpg", cropped, [int(cv2.IMWRITE_JPEG_QUALITY), 84])
    if not ok_enc:
        raise RuntimeError(f"JPEG re-encode failed for {strip_path}")
    return buf.tobytes()


def validate_triage_payload(data: dict[str, Any]) -> dict[str, Any]:
    verdict = str(data.get("verdict") or "NEEDS_HUMAN_REVIEW").upper().strip()
    if verdict not in VALID_VERDICTS:
        verdict = "NEEDS_HUMAN_REVIEW"
    start_issue = str(data.get("start_issue") or "unclear").lower().strip()
    if start_issue not in VALID_START_ISSUES:
        start_issue = "unclear"
    end_issue = str(data.get("end_issue") or "unclear").lower().strip()
    if end_issue not in VALID_END_ISSUES:
        end_issue = "unclear"
    try:
        conf = float(data.get("confidence", 0.5))
    except (TypeError, ValueError):
        conf = 0.5
    conf = max(0.0, min(1.0, conf))
    reason = str(data.get("reason") or "").replace("\n", " ").strip()[:140]
    return {
        "verdict": verdict,
        "confidence": round(conf, 3),
        "start_issue": start_issue,
        "end_issue": end_issue,
        "person_lifting_in_middle": bool(data.get("person_lifting_in_middle", False)),
        "reason": reason,
    }


def _build_user_prompt(target: ClipTarget, probed_dur: float | None) -> str:
    dur = probed_dur if probed_dur is not None else target.duration_sec
    dur_str = f"{dur:.1f}s" if dur is not None else "unknown"
    reps_str = f"{target.logged_reps:g}" if target.logged_reps is not None else "unknown"
    return (
        f"Exercise: {target.ex_name}\n"
        f"Camera: {target.camera}\n"
        f"Clip duration: {dur_str}\n"
        f"Logged reps: {reps_str}\n"
        "Inspect the 5 frames (5%, 25%, 50%, 75%, 94% of duration) and classify the clip trim."
    )


def _is_quota_error(exc: Exception) -> bool:
    msg = str(exc).upper()
    return "RESOURCE_EXHAUSTED" in msg or "429" in msg or "QUOTA" in msg


def classify_one_clip(
    client: Any,
    target: ClipTarget,
    *,
    model_name: str,
    gt_row: dict[str, Any] | None,
    max_retries: int = 3,
) -> tuple[dict[str, Any], bool]:
    """Return ``(record, was_quota_error)``."""
    from google.genai import types  # type: ignore

    probed_dur: float | None = None
    if target.mp4_path is not None:
        jpeg_bytes, probed_dur = render_clean_strip_jpeg(target.mp4_path)
    elif target.strip_path is not None:
        jpeg_bytes = crop_existing_strip_jpeg(target.strip_path)
    else:
        raise RuntimeError(f"No video or strip source for {target.clip_id}")

    prompt = _build_user_prompt(target, probed_dur)
    contents = [
        types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"),
        prompt,
    ]
    cfg = types.GenerateContentConfig(
        system_instruction=SYSTEM_INSTRUCTIONS,
        temperature=0.0,
        response_mime_type="application/json",
        response_schema=TRIAGE_RESPONSE_SCHEMA,
    )

    last_exc: Exception | None = None
    for attempt in range(max_retries):
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=contents,
                config=cfg,
            )
            txt = (resp.text or "").strip()
            parsed = json.loads(txt)
            clean = validate_triage_payload(parsed)
            gt_expected = _gt_expected_label(gt_row) if gt_row else None
            rec = {
                "clip_id": target.clip_id,
                "file_name": target.file_name,
                "date": target.date,
                "ex_name": target.ex_name,
                "ex_id": target.ex_id,
                "camera": target.camera,
                "duration_sec": round(probed_dur if probed_dur is not None else (target.duration_sec or 0.0), 2),
                "logged_reps": target.logged_reps,
                "source_kind": target.source_kind,
                "model": model_name,
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "gt_expected": gt_expected,
                "gt_auto_status": gt_row.get("autoStatus") if gt_row else None,
                "gt_verdicts": gt_row.get("verdicts") if gt_row else None,
                **clean,
            }
            return rec, False
        except Exception as exc:
            last_exc = exc
            if attempt < max_retries - 1:
                time.sleep(1.5 * (2**attempt))
    assert last_exc is not None
    raise last_exc


def load_checkpoint(path: Path) -> dict[str, dict[str, Any]]:
    done: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return done
    for ln in path.read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        try:
            rec = json.loads(ln)
            cid = str(rec.get("clip_id") or "")
            if cid and rec.get("verdict") in VALID_VERDICTS:
                done[cid] = rec
        except Exception:
            continue
    return done


def build_summary_and_report(
    records: list[dict[str, Any]],
    *,
    mode: str,
    model_name: str,
    out_summary_json: Path,
    out_report_md: Path,
) -> dict[str, Any]:
    verdict_counts = Counter(r.get("verdict", "UNKNOWN") for r in records)
    source_counts = Counter(r.get("source_kind", "unknown") for r in records)

    # Agreement matrix vs ground truth (focus on unambiguous buckets)
    matrix: dict[str, Counter[str]] = {}
    unambig_total = 0
    unambig_exact = 0
    binary_total = 0
    binary_agree = 0
    for r in records:
        gt = r.get("gt_expected")
        pred = r.get("verdict")
        if not gt:
            continue
        matrix.setdefault(gt, Counter())[pred] += 1
        if gt in ("CLEAN", "TRIM_LOOSE", "CUT_SHORT", "NOT_A_LIFT"):
            unambig_total += 1
            if pred == gt:
                unambig_exact += 1
        if gt in ("CLEAN", "NOT_A_LIFT"):
            binary_total += 1
            if (gt == "CLEAN" and pred == "CLEAN") or (gt == "NOT_A_LIFT" and pred in ("NOT_A_LIFT", "NEEDS_HUMAN_REVIEW")):
                binary_agree += 1

    # Prioritize human review queue
    priority_rank = {
        "NOT_A_LIFT": 0,
        "CUT_SHORT": 1,
        "NEEDS_HUMAN_REVIEW": 2,
        "TRIM_LOOSE": 3,
        "CLEAN": 4,
    }
    flagged = [r for r in records if r.get("verdict") != "CLEAN"]
    flagged.sort(key=lambda r: (priority_rank.get(r.get("verdict", ""), 9), r.get("confidence", 0.5), r.get("date", "")))

    summary = {
        "mode": mode,
        "model": model_name,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "total_clips": len(records),
        "verdict_counts": dict(verdict_counts),
        "source_counts": dict(source_counts),
        "gt_unambiguous_total": unambig_total,
        "gt_exact_agreement": round(unambig_exact / unambig_total, 4) if unambig_total else None,
        "gt_clean_vs_nonlift_total": binary_total,
        "gt_clean_vs_nonlift_agreement": round(binary_agree / binary_total, 4) if binary_total else None,
        "agreement_matrix": {k: dict(v) for k, v in sorted(matrix.items())},
        "flagged_count": len(flagged),
        "review_queue": [
            {
                "clip_id": r["clip_id"],
                "date": r["date"],
                "ex_name": r["ex_name"],
                "verdict": r["verdict"],
                "confidence": r["confidence"],
                "start_issue": r["start_issue"],
                "end_issue": r["end_issue"],
                "reason": r["reason"],
                "gt_expected": r.get("gt_expected"),
            }
            for r in flagged
        ],
    }

    out_summary_json.parent.mkdir(parents=True, exist_ok=True)
    out_summary_json.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    lines = [
        f"# Gemini Vision Triage Report ({mode})",
        "",
        f"- **Model:** `{model_name}`",
        f"- **Generated:** `{summary['generated_at']}`",
        f"- **Total clips triaged:** `{len(records)}` ({dict(source_counts)})",
        f"- **Verdicts:** {dict(verdict_counts)}",
    ]
    if unambig_total:
        lines.append(
            f"- **GT exact agreement (4-class):** `{unambig_exact}/{unambig_total}` (`{100.0 * unambig_exact / unambig_total:.1f}%`)"
        )
    if binary_total:
        lines.append(
            f"- **GT CLEAN vs NOT_A_LIFT agreement:** `{binary_agree}/{binary_total}` (`{100.0 * binary_agree / binary_total:.1f}%`)"
        )
    lines.extend(["", "## Agreement Matrix (GT row -> Gemini predictions)", ""])
    for gt_k, preds in sorted(matrix.items()):
        lines.append(f"- **{gt_k}:** {dict(preds)}")
    lines.extend(["", f"## Top Flagged Clips ({len(flagged)} total)", ""])
    lines.append("| Date | Exercise | Verdict | Reason |")
    lines.append("| --- | --- | --- | --- |")
    for r in flagged[:40]:
        reason_s = (r.get("reason") or "").replace("|", "/")
        lines.append(f"| {r['date']} | {r['ex_name']} | `{r['verdict']}` ({r['confidence']:.2f}) | {reason_s} |")
    out_report_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Gemini Vision 5-frame proof-strip triage")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--pilot", action="store_true", help="Run 12-clip stratified GT pilot")
    group.add_argument("--all", action="store_true", help="Run full resumable triage")
    group.add_argument("--rescore-only", action="store_true", help="Refresh GT fields & reports from existing JSONL with zero API calls")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--workers", type=int, default=MAX_WORKERS)
    parser.add_argument("--force", action="store_true", help="Ignore existing checkpoint records")
    args = parser.parse_args()

    gt_by_file = _load_ground_truth_by_file(args.root)
    audits_dir = args.root / "audits"
    audits_dir.mkdir(parents=True, exist_ok=True)

    if args.rescore_only:
        ckpt_path = audits_dir / "gemini_vision_triage.jsonl"
        summary_path = audits_dir / "gemini_vision_triage_summary.json"
        report_path = audits_dir / "gemini_vision_triage_report.md"
        done_map = load_checkpoint(ckpt_path)
        if not done_map:
            print(f"[triage] ERROR: no existing records in {ckpt_path}")
            return 1
        updated_records: list[dict[str, Any]] = []
        changed = 0
        for rec in done_map.values():
            fn = str(rec.get("file_name") or "")
            gt_row = gt_by_file.get(fn)
            new_exp = _gt_expected_label(gt_row) if gt_row else None
            new_status = gt_row.get("autoStatus") if gt_row else None
            new_verdicts = gt_row.get("verdicts") if gt_row else None
            if (
                rec.get("gt_expected") != new_exp
                or rec.get("gt_auto_status") != new_status
                or rec.get("gt_verdicts") != new_verdicts
            ):
                changed += 1
            rec["gt_expected"] = new_exp
            rec["gt_auto_status"] = new_status
            rec["gt_verdicts"] = new_verdicts
            updated_records.append(rec)
        updated_records.sort(key=lambda r: (r.get("date", ""), r.get("file_name", "")))
        ckpt_path.write_text("\n".join(json.dumps(r) for r in updated_records) + "\n", encoding="utf-8")
        summary = build_summary_and_report(
            updated_records,
            mode="all",
            model_name=str(updated_records[0].get("model") or args.model),
            out_summary_json=summary_path,
            out_report_md=report_path,
        )
        print(f"[triage] RESCORE ONLY: refreshed {len(updated_records)} records ({changed} GT labels updated, 0 API calls)")
        print("[triage] SUMMARY:", json.dumps({k: v for k, v in summary.items() if k != "review_queue"}, indent=2))
        return 0

    from google import genai  # type: ignore

    api_key = resolve_gemini_api_key(args.root)
    client = genai.Client(api_key=api_key)

    all_targets = build_clip_targets(args.root)
    targets = select_pilot_targets(all_targets, gt_by_file) if args.pilot else all_targets

    ckpt_path = audits_dir / ("gemini_vision_triage_pilot.jsonl" if args.pilot else "gemini_vision_triage.jsonl")
    summary_path = audits_dir / ("gemini_vision_triage_pilot_summary.json" if args.pilot else "gemini_vision_triage_summary.json")
    report_path = audits_dir / ("gemini_vision_triage_pilot_report.md" if args.pilot else "gemini_vision_triage_report.md")

    done_map = {} if args.force else load_checkpoint(ckpt_path)
    pending = [t for t in targets if t.clip_id not in done_map]
    print(
        f"[triage] mode={'pilot' if args.pilot else 'all'} model={args.model} "
        f"targets={len(targets)} cached={len(done_map)} pending={len(pending)}"
    )

    if pending:
        t0 = time.time()
        write_lock = threading.Lock()
        quota_streak = 0
        errors: list[str] = []
        abort_flag = threading.Event()
        completed = 0

        if args.force and ckpt_path.exists():
            ckpt_path.unlink()

        with ckpt_path.open("a", encoding="utf-8") as fh:
            def _worker(tgt: ClipTarget) -> tuple[ClipTarget, dict[str, Any] | None, Exception | None]:
                if abort_flag.is_set():
                    return tgt, None, RuntimeError("aborted_due_to_quota")
                try:
                    rec, _ = classify_one_clip(
                        client,
                        tgt,
                        model_name=args.model,
                        gt_row=gt_by_file.get(tgt.file_name),
                    )
                    return tgt, rec, None
                except Exception as exc:
                    return tgt, None, exc

            with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
                futs = [pool.submit(_worker, tgt) for tgt in pending]
                for fut in concurrent.futures.as_completed(futs):
                    tgt, rec, exc = fut.result()
                    completed += 1
                    if exc is not None:
                        msg = f"{tgt.clip_id}: {type(exc).__name__}: {str(exc)[:180]}"
                        errors.append(msg)
                        if _is_quota_error(exc):
                            quota_streak += 1
                            if quota_streak >= CONSECUTIVE_QUOTA_ABORT:
                                abort_flag.set()
                                print(f"[triage] ABORT: {quota_streak} consecutive quota/429 errors: {msg}")
                        else:
                            quota_streak = 0
                        print(f"[triage] ERR {msg}")
                        continue
                    assert rec is not None
                    quota_streak = 0
                    with write_lock:
                        fh.write(json.dumps(rec) + "\n")
                        fh.flush()
                        done_map[tgt.clip_id] = rec
                    if completed % 25 == 0 or completed == len(pending) or args.pilot:
                        print(
                            f"[triage] {completed}/{len(pending)} done | {tgt.file_name} -> "
                            f"{rec['verdict']} ({rec['confidence']:.2f}) gt={rec.get('gt_expected')}"
                        )

        elapsed = time.time() - t0
        print(f"[triage] finished batch in {elapsed:.1f}s (errors={len(errors)})")
        if abort_flag.is_set():
            print("[triage] Exiting with code 2 due to persistent 429/RESOURCE_EXHAUSTED quota errors.")
            return 2

    final_records = [done_map[t.clip_id] for t in targets if t.clip_id in done_map]
    summary = build_summary_and_report(
        final_records,
        mode="pilot" if args.pilot else "all",
        model_name=args.model,
        out_summary_json=summary_path,
        out_report_md=report_path,
    )
    print("[triage] SUMMARY:", json.dumps({k: v for k, v in summary.items() if k != "review_queue"}, indent=2))
    print(f"[triage] Wrote: {ckpt_path}, {summary_path}, {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
