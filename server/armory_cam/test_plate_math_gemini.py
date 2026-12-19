"""20-still Gemini 3.5 Flash barbell & Smith Machine plate-math accuracy test.

Compares Blind vs. PREV-weight-context accuracy on 20 real ArmoryCam mid-set
1080p frames (12 Barbell + 8 Smith Machine) paired as ``[Wide | Zoomed Sleeve]``
crops. Uses exact logged weights from ``armory-fit-latest.json``.

Usage:
    python server/armory_cam/test_plate_math_gemini.py
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import cv2
import numpy as np

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import gemini_vision_triage as gvt  # noqa: E402

DEFAULT_ROOT = Path(r"S:\ArmoryCam")
DEFAULT_BACKUP = Path(r"J:\My Drive\Backups\ArmoryFit Backup\armory-fit-latest.json")
DEFAULT_MODEL = "gemini-flash-latest"

# Padded sleeve/plate crops calibrated from bar_tracker.STATION_ROIS
RACK_SLEEVE_ROI = (0.04, 0.15, 0.46, 0.92)
SMITH_SLEEVE_ROIS = (
    (0.58, 0.10, 0.99, 0.92),
    (0.00, 0.14, 0.42, 0.92),
)

RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "estimated_total_lb": {"type": "number"},
        "plates_per_side_lb": {"type": "array", "items": {"type": "number"}},
        "bar_tare_lb": {"type": "number"},
        "matches_prev": {"type": "string", "enum": ["same", "heavier", "lighter", "unknown"]},
        "visibility": {"type": "string", "enum": ["clear", "partial", "occluded"]},
        "confidence": {"type": "number"},
        "reason": {"type": "string"},
    },
    "required": [
        "estimated_total_lb",
        "plates_per_side_lb",
        "bar_tare_lb",
        "matches_prev",
        "visibility",
        "confidence",
        "reason",
    ],
}

SYSTEM_INSTRUCTIONS = """You are reading weight plates loaded on a barbell or Smith machine in a home gym.
Each image has two panels side-by-side:
- Left panel: wide context view of the lifter and station.
- Right panel: zoomed-in view of the loaded sleeve(s) and plates.

Gym equipment notes:
- Standard Olympic barbell empty bar = 45 lb.
- Standard cast/bumper plates per side are typically 45, 35, 25, 10, 5, and 2.5 lb.
- Assume the bar is loaded symmetrically (total = bar_tare_lb + 2 * sum(plates_per_side_lb)).
- Smith machine logged weights in this gym are usually round 10 lb multiples.

Return strictly JSON matching the schema. Keep `reason` <= 140 chars."""


def _kg_to_lb_half(val: float) -> float:
    return round(float(val) * 2.20462262 / 0.5) * 0.5


def _probe_video(path: Path) -> tuple[float, int, float]:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return 0.0, 0, 24.0
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
        if fps <= 1.0 or fps > 120.0:
            fps = 24.0
        nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        return (nf / fps if fps > 0 else 0.0), nf, fps
    finally:
        cap.release()


def select_20_plate_clips(root: Path, backup_path: Path) -> list[dict[str, Any]]:
    """Select 12 Barbell + 8 Smith clips matched to exact logged ArmoryFit weight & PREV."""
    af = json.loads(backup_path.read_text(encoding="utf-8"))
    sessions = sorted(
        [s for s in (af.get("sessions") or []) if isinstance(s, dict) and s.get("exs")],
        key=lambda x: x.get("startMs") or 0,
    )

    set_info: dict[str, dict[str, Any]] = {}
    last_w: dict[str, float] = {}
    for sess in sessions:
        sess_ws: dict[str, list[float]] = defaultdict(list)
        sess_ms = int(sess.get("startMs") or 0)
        date_s = time.strftime("%Y-%m-%d", time.localtime(sess_ms / 1000.0)) if sess_ms else ""
        for ex in sess.get("exs") or []:
            eid = str(ex.get("exId") or "")
            pw = last_w.get(eid)
            for st in ex.get("sets") or []:
                sid = str(st.get("id") or "")
                w = st.get("w")
                if sid and w is not None and float(w) > 0:
                    w_lb = _kg_to_lb_half(float(w))
                    prev_lb = _kg_to_lb_half(pw) if pw is not None else None
                    set_info[sid] = {
                        "ex_id": eid,
                        "weight_lb": w_lb,
                        "prev_lb": prev_lb,
                        "reps": st.get("r"),
                        "date": date_s,
                    }
                    sess_ws[eid].append(float(w))
        for eid, ws in sess_ws.items():
            last_w[eid] = max(ws)

    mp4s = {p.name: p for p in (root / "clips").rglob("*.mp4") if ".trash" not in p.parts}

    quotas = {
        "deadlift": 4,
        "low-bar-squat": 4,
        "barbell-bench-press": 4,
        "smith-machine-overhead-press": 3,
        "smith-machine-romanian-deadlift": 3,
        "smith-machine-row": 2,
    }
    candidates: dict[str, list[dict[str, Any]]] = {k: [] for k in quotas}
    seen_files: set[str] = set()

    for v in af.get("videos") or []:
        fn = str(v.get("fileName") or "").strip()
        if not fn or fn not in mp4s or fn in seen_files:
            continue
        eid = str(v.get("exId") or "").lower()
        if eid not in quotas:
            continue
        info = set_info.get(str(v.get("setId") or ""))
        if not info:
            continue
        dur, nf, _ = _probe_video(mp4s[fn])
        if dur < 5.0 or nf < 20:
            continue
        seen_files.add(fn)
        group = "smith" if eid.startswith("smith-") else "barbell"
        candidates[eid].append(
            {
                "file_name": fn,
                "mp4_path": str(mp4s[fn]),
                "date": info["date"] or mp4s[fn].parent.name,
                "ex_id": eid,
                "ex_name": eid.replace("-", " ").title(),
                "group": group,
                "camera": str(v.get("camera") or ("Smith Cam" if group == "smith" else "Rack Cam")),
                "duration_sec": round(dur, 2),
                "true_weight_lb": float(info["weight_lb"]),
                "prev_weight_lb": float(info["prev_lb"]) if info["prev_lb"] is not None else None,
            }
        )

    # Pick diverse dates & weights within each quota
    picked: list[dict[str, Any]] = []
    for eid, q in quotas.items():
        pool = sorted(candidates[eid], key=lambda c: (c["prev_weight_lb"] is None, c["date"], c["true_weight_lb"]))
        chosen: list[dict[str, Any]] = []
        used_keys: set[tuple[str, float]] = set()
        # First pass: unique (date, weight)
        for c in pool:
            k = (c["date"], c["true_weight_lb"])
            if k not in used_keys:
                chosen.append(c)
                used_keys.add(k)
                if len(chosen) >= q:
                    break
        # Second pass: unique date
        if len(chosen) < q:
            used_fn = {c["file_name"] for c in chosen}
            for c in pool:
                if c["file_name"] in used_fn:
                    continue
                chosen.append(c)
                if len(chosen) >= q:
                    break
        picked.extend(chosen[:q])
    return picked


def build_two_panel_crop(clip: dict[str, Any], out_dir: Path) -> tuple[bytes, Path]:
    """Extract mid-set 1080p frame and build ``[Wide Context | Zoomed Sleeve]`` JPEG."""
    p = Path(clip["mp4_path"])
    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open {p}")
    try:
        nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fi = min(max(0, int(round(0.50 * (nf - 1)))), max(0, nf - 1))
        cap.set(cv2.CAP_PROP_POS_FRAMES, fi)
        ok, fr = cap.read()
        if not ok or fr is None:
            raise RuntimeError(f"Cannot decode mid frame from {p}")
    finally:
        cap.release()

    h, w = fr.shape[:2]
    wide_h = 540
    wide_w = max(320, int(round(wide_h * w / max(1, h))))
    wide = cv2.resize(fr, (wide_w, wide_h), interpolation=cv2.INTER_AREA)

    if clip["group"] == "smith":
        # Side-by-side left & right Smith sleeve crops stacked vertically (since either end can show better)
        halves = []
        for x0, y0, x1, y1 in SMITH_SLEEVE_ROIS:
            cx0, cy0 = int(x0 * w), int(y0 * h)
            cx1, cy1 = int(x1 * w), int(y1 * h)
            sub = fr[cy0:cy1, cx0:cx1]
            sub_h = wide_h // 2
            sub_w = max(220, int(round(sub_h * sub.shape[1] / max(1, sub.shape[0]))))
            halves.append(cv2.resize(sub, (sub_w, sub_h), interpolation=cv2.INTER_CUBIC))
        max_sw = max(a.shape[1] for a in halves)
        padded = []
        for a in halves:
            if a.shape[1] < max_sw:
                pad = np.full((a.shape[0], max_sw - a.shape[1], 3), 18, dtype=np.uint8)
                a = np.hstack([a, pad])
            padded.append(a)
        zoom = np.vstack(padded)
    else:
        x0, y0, x1, y1 = RACK_SLEEVE_ROI
        cx0, cy0 = int(x0 * w), int(y0 * h)
        cx1, cy1 = int(x1 * w), int(y1 * h)
        sub = fr[cy0:cy1, cx0:cx1]
        zoom_w = max(260, int(round(wide_h * sub.shape[1] / max(1, sub.shape[0]))))
        zoom = cv2.resize(sub, (zoom_w, wide_h), interpolation=cv2.INTER_CUBIC)

    div = np.full((wide_h, 4, 3), 25, dtype=np.uint8)
    sheet = np.hstack([wide, div, zoom])
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{Path(clip['file_name']).stem}.jpg"
    ok_enc, buf = cv2.imencode(".jpg", sheet, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
    if not ok_enc:
        raise RuntimeError(f"Encode failed for {clip['file_name']}")
    out_path.write_bytes(buf.tobytes())
    return buf.tobytes(), out_path


def query_plate_math(
    client: Any,
    model_name: str,
    jpeg_bytes: bytes,
    clip: dict[str, Any],
    *,
    with_prev: bool,
) -> dict[str, Any]:
    from google.genai import types  # type: ignore

    prompt = (
        f"Exercise: {clip['ex_name']}\n"
        f"Camera: {clip['camera']}\n"
        f"Equipment: {'Smith Machine' if clip['group'] == 'smith' else 'Olympic Barbell (45 lb bar)'}\n"
    )
    if with_prev and clip.get("prev_weight_lb") is not None:
        prompt += (
            f"Previous session logged weight for this lift: {clip['prev_weight_lb']:g} lb.\n"
            "Check if the plates look identical, heavier, or lighter than that prior weight, "
            "then give your best estimate of total loaded weight in lb.\n"
        )
    else:
        prompt += "Estimate the total loaded weight in lb strictly from the visible plates.\n"

    cfg = types.GenerateContentConfig(
        system_instruction=SYSTEM_INSTRUCTIONS,
        temperature=0.0,
        response_mime_type="application/json",
        response_schema=RESPONSE_SCHEMA,
    )
    contents = [types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"), prompt]
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            resp = client.models.generate_content(model=model_name, contents=contents, config=cfg)
            data = json.loads((resp.text or "").strip())
            est = float(data.get("estimated_total_lb") or 0.0)
            return {
                "estimated_total_lb": round(est, 1),
                "plates_per_side_lb": data.get("plates_per_side_lb") or [],
                "bar_tare_lb": float(data.get("bar_tare_lb") or 0.0),
                "matches_prev": str(data.get("matches_prev") or "unknown"),
                "visibility": str(data.get("visibility") or "occluded"),
                "confidence": round(max(0.0, min(1.0, float(data.get("confidence") or 0.0))), 3),
                "reason": str(data.get("reason") or "").replace("\n", " ").strip()[:140],
                "abs_error_lb": round(abs(est - float(clip["true_weight_lb"])), 1),
            }
        except Exception as exc:
            last_exc = exc
            msg = str(exc).upper()
            if "402" in msg or "RESOURCE_EXHAUSTED" in msg or "429" in msg:
                raise
            if attempt < 2:
                time.sleep(1.5 * (2**attempt))
    assert last_exc is not None
    raise last_exc


def summarize_mode(results: list[dict[str, Any]], key: str) -> dict[str, Any]:
    if not results:
        return {"n": 0}
    errs = [float(r[key]["abs_error_lb"]) for r in results]
    n = len(errs)
    return {
        "n": n,
        "exact_match": sum(1 for e in errs if e <= 0.5),
        "exact_pct": round(100.0 * sum(1 for e in errs if e <= 0.5) / n, 1),
        "within_5lb": sum(1 for e in errs if e <= 5.0),
        "within_5lb_pct": round(100.0 * sum(1 for e in errs if e <= 5.0) / n, 1),
        "within_10lb": sum(1 for e in errs if e <= 10.0),
        "within_10lb_pct": round(100.0 * sum(1 for e in errs if e <= 10.0) / n, 1),
        "mae_lb": round(float(np.mean(errs)), 1),
        "median_err_lb": round(float(np.median(errs)), 1),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="20-still Gemini plate-math accuracy test")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--backup", type=Path, default=DEFAULT_BACKUP)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()

    from google import genai  # type: ignore

    client = genai.Client(api_key=gvt.resolve_gemini_api_key(args.root))
    clips = select_20_plate_clips(args.root, args.backup)
    print(f"[plate] Selected {len(clips)} clips: {dict(Counter(c['group'] for c in clips))} | {dict(Counter(c['ex_id'] for c in clips))}")
    if not clips:
        print("[plate] ERROR: no matching clips")
        return 1

    crops_dir = args.root / "audits" / "plate_math_crops"
    t0 = time.time()

    def _run_one(clip: dict[str, Any]) -> dict[str, Any]:
        jpeg_bytes, crop_path = build_two_panel_crop(clip, crops_dir)
        blind = query_plate_math(client, args.model, jpeg_bytes, clip, with_prev=False)
        ctx = query_plate_math(client, args.model, jpeg_bytes, clip, with_prev=True)
        return {**clip, "crop_path": str(crop_path), "blind": blind, "with_prev": ctx}

    results: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = [pool.submit(_run_one, c) for c in clips]
        for i, fut in enumerate(concurrent.futures.as_completed(futs), 1):
            r = fut.result()
            results.append(r)
            print(
                f"[plate] {i}/{len(clips)} {r['ex_name']} true={r['true_weight_lb']:g} prev={r['prev_weight_lb']} | "
                f"blind={r['blind']['estimated_total_lb']:g} (err {r['blind']['abs_error_lb']:g}) | "
                f"ctx={r['with_prev']['estimated_total_lb']:g} (err {r['with_prev']['abs_error_lb']:g})"
            )

    results.sort(key=lambda r: (r["group"], r["ex_id"], r["date"], r["file_name"]))
    bb = [r for r in results if r["group"] == "barbell"]
    sm = [r for r in results if r["group"] == "smith"]
    with_prev_only = [r for r in results if r.get("prev_weight_lb") is not None]

    summary = {
        "model": args.model,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "elapsed_sec": round(time.time() - t0, 1),
        "all_blind": summarize_mode(results, "blind"),
        "all_with_prev": summarize_mode(results, "with_prev"),
        "subset_has_prev_blind": summarize_mode(with_prev_only, "blind"),
        "subset_has_prev_ctx": summarize_mode(with_prev_only, "with_prev"),
        "barbell_blind": summarize_mode(bb, "blind"),
        "barbell_with_prev": summarize_mode(bb, "with_prev"),
        "smith_blind": summarize_mode(sm, "blind"),
        "smith_with_prev": summarize_mode(sm, "with_prev"),
        "visibility_counts": dict(Counter(r["blind"]["visibility"] for r in results)),
    }

    out_json = args.root / "audits" / "plate_math_test.json"
    out_md = args.root / "audits" / "plate_math_report.md"
    out_json.write_text(json.dumps({"summary": summary, "results": results}, indent=2), encoding="utf-8")

    lines = [
        "# Barbell & Smith Plate-Math Test Report",
        "",
        f"- **Model:** `{args.model}` | **Clips:** `{len(results)}` (Barbell: `{len(bb)}`, Smith: `{len(sm)}`, with PREV weight: `{len(with_prev_only)}`)",
        f"- **Elapsed:** `{summary['elapsed_sec']} s` | **Visibility:** {summary['visibility_counts']}",
        "",
        "| Slice | Mode | Exact | Within 5 lb | Within 10 lb | Avg Error |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for label, key in (
        ("All (20)", "all_blind"),
        ("All (20)", "all_with_prev"),
        ("Barbell (12)", "barbell_blind"),
        ("Barbell (12)", "barbell_with_prev"),
        ("Smith (8)", "smith_blind"),
        ("Smith (8)", "smith_with_prev"),
    ):
        s = summary[key]
        mode_lbl = "Blind" if "blind" in key else "With PREV"
        lines.append(
            f"| {label} | {mode_lbl} | {s['exact_match']}/{s['n']} ({s['exact_pct']}%) | "
            f"{s['within_5lb']}/{s['n']} ({s['within_5lb_pct']}%) | "
            f"{s['within_10lb']}/{s['n']} ({s['within_10lb_pct']}%) | {s['mae_lb']} lb |"
        )
    lines.extend(["", "## Per-Clip Results", "", "| Exercise | True | Prev | Blind | With PREV | Vis |", "| --- | --- | --- | --- | --- | --- |"])
    for r in results:
        lines.append(
            f"| {r['date']} {r['ex_name']} | {r['true_weight_lb']:g} | {r['prev_weight_lb'] or '—'} | "
            f"{r['blind']['estimated_total_lb']:g} ({r['blind']['abs_error_lb']:g}) | "
            f"{r['with_prev']['estimated_total_lb']:g} ({r['with_prev']['abs_error_lb']:g}) | {r['blind']['visibility']} |"
        )
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("[plate] SUMMARY:", json.dumps(summary, indent=2))
    print(f"[plate] Wrote {out_json} and {out_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
