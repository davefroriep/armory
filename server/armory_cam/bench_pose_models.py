"""A/B benchmark harness for Armory Cam pose models, smoothing, rep priors, and LOO calibration.

Evaluates against the 50 manually-verified clips in `S:\\ArmoryCam\\audits\\ground_truth_index.json`.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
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
import nightly_clip_audit as nca  # noqa: E402

DEFAULT_ROOT = Path(r"S:\ArmoryCam")
DEFAULT_OUT = DEFAULT_ROOT / "audits" / "pose_model_benchmark.json"


def _resolve_gt_entries(root: Path) -> list[dict[str, Any]]:
    """Load `ground_truth_index.json` and resolve true video paths and camera names."""
    audits_dir = root / "audits"
    clips_dir = root / "clips"
    gt_path = audits_dir / "ground_truth_index.json"
    gt_raw = json.loads(gt_path.read_text(encoding="utf-8"))

    # Camera lookup from clips/index.jsonl + clip_audit JSONs + clip_review JSONs
    cam_by_fn: dict[str, str] = {}
    idx_path = clips_dir / "index.jsonl"
    if idx_path.is_file():
        for line in idx_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                fn = str(row.get("fileName") or "").strip()
                cam = str(row.get("camera") or "").strip()
                if fn and cam:
                    cam_by_fn[fn] = cam
            except Exception:
                continue

    cam_by_key: dict[str, str] = {}
    for af in audits_dir.glob("*_clip_audit.json"):
        try:
            doc = json.loads(af.read_text(encoding="utf-8"))
        except Exception:
            continue
        slug = af.name.split("_clip_audit.json")[0]
        for s in doc.get("sets") or []:
            sk = s.get("setKey")
            cam = str(s.get("camera") or "").strip()
            if sk and cam:
                cam_by_key[f"{slug}|{sk}"] = cam

    rev_by_key: dict[str, dict[str, Any]] = {}
    for rf in (audits_dir / "reviews").glob("*_clip_review.json"):
        try:
            doc = json.loads(rf.read_text(encoding="utf-8"))
        except Exception:
            continue
        slug = str(doc.get("slug") or "")
        for sk, ent in (doc.get("sets") or {}).items():
            if isinstance(ent, dict):
                rev_by_key[f"{slug}|{sk}"] = ent

    review_clip_files = {p.name: p for p in (audits_dir / "review_clips").rglob("*.mp4")}

    entries: list[dict[str, Any]] = []
    for gt_key, item in gt_raw.items():
        if not isinstance(item, dict):
            continue
        fn = str(item.get("fileName") or "").strip()
        dt = str(item.get("date") or "").strip()
        vpath: Path | None = None
        if fn and dt and (clips_dir / dt / fn).is_file():
            vpath = clips_dir / dt / fn
        elif fn and fn in review_clip_files:
            vpath = review_clip_files[fn]
        else:
            rev = rev_by_key.get(gt_key, {})
            rurl = str(rev.get("reviewClipUrl") or rev.get("lanUrl") or "").strip()
            if rurl and Path(rurl).name in review_clip_files:
                vpath = review_clip_files[Path(rurl).name]
        if vpath is None or not vpath.is_file():
            continue

        rev = rev_by_key.get(gt_key, {})
        cam = (
            cam_by_fn.get(fn)
            or cam_by_key.get(gt_key)
            or str(rev.get("camera") or "").strip()
        )
        if not cam:
            # Fallback to default camera for the exercise
            ex_id = str(item.get("exId") or "")
            ex_name = str(item.get("exName") or "")
            if hasattr(nca, "_default_camera_for_ex"):
                cam = nca._default_camera_for_ex(ex_id, ex_name)
            elif "bulgarian" in ex_id or "smith" in ex_id or "calf" in ex_id:
                cam = "Smith Cam"
            elif "sit" in ex_name.lower() or "leg" in ex_name.lower():
                cam = "Leg Machine Cam"
            else:
                cam = "Rack Cam"

        cap = cv2.VideoCapture(str(vpath))
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        cap.release()
        actual_dur = (nf / fps) if (fps > 0 and nf > 0) else 0.0

        entries.append({
            "gtKey": gt_key,
            "date": dt,
            "slug": str(item.get("slug") or dt),
            "exId": str(item.get("exId") or ""),
            "exName": str(item.get("exName") or ""),
            "camera": cam,
            "fileName": fn,
            "videoPath": vpath,
            "actualDurSec": round(actual_dur, 2),
            "origDurSec": item.get("origDurSec"),
            "trimStartSec": item.get("trimStartSec"),
            "trimEndSec": item.get("trimEndSec"),
            "loggedReps": item.get("loggedReps"),
            "groundTruthReps": item.get("groundTruthReps"),
            "verdicts": list(item.get("verdicts") or []),
            "notes": str(item.get("notes") or ""),
        })
    return entries


def _is_usable_gt(notes: str) -> bool:
    low = (notes or "").strip().lower()
    return not any(tok in low for tok in ("non lift", "shouldnt use", "shouldn't use"))


def _iou_1d(a0: float, a1: float, b0: float, b1: float) -> float:
    if a1 <= a0 or b1 <= b0:
        return 0.0
    inter = max(0.0, min(a1, b1) - max(a0, b0))
    union = max(a1, b1) - min(a0, b0)
    return (inter / union) if union > 0 else 0.0


def _ensure_model_weights(model_spec: str) -> Path:
    """Resolve and pre-download weights into `S:\\ArmoryCam\\models\\pose`."""
    import gc
    import torch

    p = ld.resolve_pose_model_path(model_spec)
    ld.set_default_pose_model(p)
    bt.set_pose_veto_model_override(None)
    ld.clear_pose_model_cache()
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    bt.set_pose_veto_model_override(p)
    # Trigger download & warm-up once before timing clips
    _ = ld.get_pose_model(p)
    _, dev = bt._get_pose_veto_model()
    print(f"  Loaded {p.name} (lift_dev={ld._resolve_pose_device()}, veto_dev={dev})", flush=True)
    return p


def evaluate_model(
    entries: list[dict[str, Any]],
    model_spec: str,
    *,
    root: Path = DEFAULT_ROOT,
    use_one_euro: bool = False,
    use_logged_reps: bool = False,
    calibrate_loo: bool = False,
) -> dict[str, Any]:
    """Run all GT clips through `audit_clip_video` under the given configuration."""
    import torch

    model_path = _ensure_model_weights(model_spec)
    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()

    # Optional Leave-One-Out calibration cache by date (extract once, aggregate per held-out date in <50ms)
    cal_by_date: dict[str, dict[str, Any]] = {}
    if calibrate_loo:
        import pose_calibration as pc  # noqa: E402

        print("  Extracting golden samples once for LOO CV...", flush=True)
        samples = pc.extract_all_golden_samples(root, model_path=model_path)
        dates = sorted({e["date"] for e in entries if e.get("date")})
        for dt in dates:
            cal_by_date[dt] = pc.aggregate_golden_samples(
                samples,
                exclude_dates={dt},
                model_name=model_path.name,
            )

    orig_extract = ld.extract_pose_frames
    # Monkey-patch default use_one_euro inside extract_pose_frames if explicitly toggled
    def _patched_extract(*args: Any, **kwargs: Any) -> Any:
        kwargs.setdefault("use_one_euro", use_one_euro)
        return orig_extract(*args, **kwargs)

    # Check if extract_pose_frames accepts use_one_euro yet (Step 2 adds it; Step 1 baseline ignores it)
    import inspect
    has_one_euro_kw = "use_one_euro" in inspect.signature(orig_extract).parameters
    has_cal_kw = "cal_profile" in inspect.signature(nca.audit_single_clip).parameters
    has_prior_kw = "use_logged_reps_prior" in inspect.signature(nca.audit_single_clip).parameters

    if has_one_euro_kw:
        ld.extract_pose_frames = _patched_extract  # type: ignore[assignment]

    rows: list[dict[str, Any]] = []
    t_all = time.perf_counter()
    try:
        for idx_ent, ent in enumerate(entries, start=1):
            vpath: Path = ent["videoPath"]
            ex_id = ent["exId"]
            ex_name = ent["exName"]
            cam = ent["camera"]
            logged_reps = ent["loggedReps"]
            gt_reps = ent["groundTruthReps"]

            cal_prof = None
            if calibrate_loo:
                import pose_calibration as pc  # noqa: E402

                profs = cal_by_date.get(ent["date"], {})
                cal_prof = pc.lookup_pose_profile(profs, ex_id=ex_id, ex_name=ex_name, camera=cam)

            kwargs: dict[str, Any] = {
                "ex_id": ex_id,
                "camera": cam,
                "ex_name": ex_name,
                "logged_reps": logged_reps,
            }
            if has_prior_kw:
                kwargs["use_logged_reps_prior"] = use_logged_reps
            if has_cal_kw:
                kwargs["cal_profile"] = cal_prof

            t0 = time.perf_counter()
            res = nca.audit_single_clip(vpath, **kwargs)
            dt_s = time.perf_counter() - t0
            if idx_ent % 10 == 0 or idx_ent == len(entries):
                print(
                    f"  [{idx_ent}/{len(entries)}] {ent['fileName']} -> {res.get('status')} "
                    f"reps={res.get('repsPerLeg') or res.get('repsDetected')} ({dt_s:.2f}s)",
                    flush=True,
                )

            status = str(res.get("status") or "")
            detected = status != "BOGUS_NON_LIFT"
            pred_s = res.get("suggestStartSec")
            pred_e = res.get("suggestEndSec")

            # For unilateral exercises, compare repsPerLeg (if present) vs groundTruthReps
            pred_reps: float | None = None
            if detected and gt_reps is not None:
                if res.get("repsPerLeg") is not None:
                    pred_reps = float(res["repsPerLeg"])
                elif res.get("repsDetected") is not None:
                    pred_reps = float(res["repsDetected"])

            rep_err = abs(pred_reps - float(gt_reps)) if (pred_reps is not None and gt_reps is not None) else None

            gt_s = ent.get("trimStartSec")
            gt_e = ent.get("trimEndSec")
            orig_d = ent.get("origDurSec")
            bounds_valid = (
                detected
                and pred_s is not None
                and pred_e is not None
                and gt_s is not None
                and gt_e is not None
                and orig_d is not None
                and abs(float(ent["actualDurSec"]) - float(orig_d)) <= 1.5
            )
            start_err = abs(float(pred_s) - float(gt_s)) if bounds_valid else None
            end_err = abs(float(pred_e) - float(gt_e)) if bounds_valid else None
            iou = _iou_1d(float(pred_s), float(pred_e), float(gt_s), float(gt_e)) if bounds_valid else None

            rows.append({
                "gtKey": ent["gtKey"],
                "exId": ex_id,
                "camera": cam,
                "fileName": ent["fileName"],
                "status": status,
                "detector": res.get("detector"),
                "detected": detected,
                "usable": _is_usable_gt(str(ent.get("notes") or "")),
                "elapsedSec": round(dt_s, 3),
                "gtReps": gt_reps,
                "predReps": pred_reps,
                "repErr": round(rep_err, 2) if rep_err is not None else None,
                "gtBounds": [gt_s, gt_e],
                "predBounds": [pred_s, pred_e],
                "startErrSec": round(start_err, 2) if start_err is not None else None,
                "endErrSec": round(end_err, 2) if end_err is not None else None,
                "iou": round(iou, 4) if iou is not None else None,
                "calibrated": bool(cal_prof and cal_prof.get("active")),
            })
    finally:
        if has_one_euro_kw:
            ld.extract_pose_frames = orig_extract  # type: ignore[assignment]

    total_sec = time.perf_counter() - t_all
    peak_vram_mb = (
        round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1)
        if torch.cuda.is_available()
        else 0.0
    )

    n_total = len(rows)
    n_det = sum(1 for r in rows if r["detected"])
    usable_rows = [r for r in rows if r.get("usable", True)]
    n_usable_total = len(usable_rows)
    n_usable_det = sum(1 for r in usable_rows if r["detected"])
    rep_errs = [r["repErr"] for r in rows if r["repErr"] is not None]
    start_errs = [r["startErrSec"] for r in rows if r["startErrSec"] is not None]
    end_errs = [r["endErrSec"] for r in rows if r["endErrSec"] is not None]
    ious = [r["iou"] for r in rows if r["iou"] is not None]

    by_ex: dict[str, dict[str, Any]] = {}
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        grouped[r["exId"]].append(r)
    for ex_id, ex_rows in sorted(grouped.items()):
        re_list = [x["repErr"] for x in ex_rows if x["repErr"] is not None]
        se_list = [x["startErrSec"] for x in ex_rows if x["startErrSec"] is not None]
        ee_list = [x["endErrSec"] for x in ex_rows if x["endErrSec"] is not None]
        iou_list = [x["iou"] for x in ex_rows if x["iou"] is not None]
        by_ex[ex_id] = {
            "n": len(ex_rows),
            "detected": sum(1 for x in ex_rows if x["detected"]),
            "repMAE": round(float(np.mean(re_list)), 2) if re_list else None,
            "exactReps": sum(1 for e in re_list if e <= 0.25),
            "startMAE": round(float(np.mean(se_list)), 2) if se_list else None,
            "endMAE": round(float(np.mean(ee_list)), 2) if ee_list else None,
            "meanIoU": round(float(np.mean(iou_list)), 4) if iou_list else None,
        }

    summary = {
        "model": model_path.name,
        "useOneEuro": bool(use_one_euro and has_one_euro_kw),
        "useLoggedReps": bool(use_logged_reps and has_prior_kw),
        "calibrateLOO": bool(calibrate_loo and has_cal_kw),
        "clipsTotal": n_total,
        "clipsDetected": n_det,
        "detectionRatePct": round(100.0 * n_det / max(1, n_total), 1),
        "usableClipsTotal": n_usable_total,
        "usableClipsDetected": n_usable_det,
        "usableDetectionRatePct": round(100.0 * n_usable_det / max(1, n_usable_total), 1),
        "repEvaluated": len(rep_errs),
        "repMAE": round(float(np.mean(rep_errs)), 3) if rep_errs else None,
        "repExactPct": round(100.0 * sum(1 for e in rep_errs if e <= 0.25) / max(1, len(rep_errs)), 1) if rep_errs else None,
        "repWithin1Pct": round(100.0 * sum(1 for e in rep_errs if e <= 1.05) / max(1, len(rep_errs)), 1) if rep_errs else None,
        "startMAE": round(float(np.mean(start_errs)), 3) if start_errs else None,
        "endMAE": round(float(np.mean(end_errs)), 3) if end_errs else None,
        "meanIoU": round(float(np.mean(ious)), 4) if ious else None,
        "avgSecPerClip": round(total_sec / max(1, n_total), 3),
        "totalSec": round(total_sec, 2),
        "peakVramMB": peak_vram_mb,
        "byExercise": by_ex,
        "rows": rows,
    }
    return summary


def _print_summary(summaries: list[dict[str, Any]]) -> None:
    hdr = (
        f"{'Model':<18} {'1E':>2} {'LR':>2} {'LOO':>3} | "
        f"{'Det':>7} {'Usable':>7} | {'RepMAE':>6} {'Exact':>6} {'<=1':>6} | "
        f"{'StartMAE':>8} {'EndMAE':>7} {'IoU':>6} | {'s/clip':>6} {'VRAM':>6}"
    )
    print(hdr)
    print("-" * len(hdr))
    for s in summaries:
        det_str = f"{s['clipsDetected']}/{s['clipsTotal']}"
        u_str = f"{s.get('usableClipsDetected', s['clipsDetected'])}/{s.get('usableClipsTotal', s['clipsTotal'])}"
        rmae = f"{s['repMAE']:.3f}" if s["repMAE"] is not None else "n/a"
        ex_p = f"{s['repExactPct']:.1f}%" if s["repExactPct"] is not None else "n/a"
        w1_p = f"{s['repWithin1Pct']:.1f}%" if s["repWithin1Pct"] is not None else "n/a"
        smae = f"{s['startMAE']:.2f}s" if s["startMAE"] is not None else "n/a"
        emae = f"{s['endMAE']:.2f}s" if s["endMAE"] is not None else "n/a"
        iou_s = f"{s['meanIoU']:.3f}" if s["meanIoU"] is not None else "n/a"
        print(
            f"{s['model']:<18} {'Y' if s['useOneEuro'] else 'N':>2} "
            f"{'Y' if s['useLoggedReps'] else 'N':>2} {'Y' if s['calibrateLOO'] else 'N':>3} | "
            f"{det_str:>7} {u_str:>7} | {rmae:>6} {ex_p:>6} {w1_p:>6} | "
            f"{smae:>8} {emae:>7} {iou_s:>6} | {s['avgSecPerClip']:>6.2f} {s['peakVramMB']:>5.0f}M"
        )
    if summaries:
        last = summaries[-1]
        print("\nPer-exercise breakdown (latest run):")
        for ex_id, ex_s in last["byExercise"].items():
            print(
                f"  {ex_id:<34} det={ex_s['detected']}/{ex_s['n']} "
                f"repMAE={ex_s['repMAE']} exact={ex_s['exactReps']} "
                f"sMAE={ex_s['startMAE']} eMAE={ex_s['endMAE']} IoU={ex_s['meanIoU']}"
            )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Benchmark Armory Cam pose models on ground-truth clips.")
    ap.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    ap.add_argument("--models", type=str, default="yolo11n-pose.pt,yolo26n-pose.pt,yolo26s-pose.pt")
    ap.add_argument("--one-euro", action=argparse.BooleanOptionalAction, default=False)
    ap.add_argument("--logged-reps", action=argparse.BooleanOptionalAction, default=False)
    ap.add_argument("--calibrate-loo", action="store_true", default=False)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args(argv)

    entries = _resolve_gt_entries(args.root)
    print(f"Loaded {len(entries)} ground-truth clips from {args.root}")
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    summaries: list[dict[str, Any]] = []
    for m in models:
        print(f"\n>>> Evaluating {m} (1-Euro={args.one_euro}, loggedReps={args.logged_reps}, LOO={args.calibrate_loo}) ...")
        res = evaluate_model(
            entries,
            m,
            root=args.root,
            use_one_euro=args.one_euro,
            use_logged_reps=args.logged_reps,
            calibrate_loo=args.calibrate_loo,
        )
        summaries.append(res)
    print()
    _print_summary(summaries)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"runs": summaries}, indent=2), encoding="utf-8")
    print(f"\nSaved benchmark results to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
