"""Sync manual trims into ground truth, rebuild pose profiles, and curate an Upper-Body calibration batch.

Generates `audits/2026-12-11-upper-cal_clip_audit.json` (and `.md` + proof strips) for the
under-calibrated Upper-body exercises so Dave can review/trim/count reps in one Blind Audit batch.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime
import json
from pathlib import Path
import sys
from typing import Any

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

import nightly_clip_audit as nca  # noqa: E402
import pose_calibration as pc  # noqa: E402

UPPER_BATCH_TARGETS: tuple[tuple[str, str, int], ...] = (
    ("Barbell Bench Press", "Rack Cam", 3),
    ("Pull-Up", "Smith Cam", 4),
    ("Smith Machine Overhead Press", "Smith Cam", 4),
    ("Lat Pulldown", "Rack Cam", 4),
    ("Chest Fly Machine", "Fly Machine Cam", 4),
    ("Rear Delt Fly", "Rack Cam", 4),
    ("Dumbbell Curl", "Rack Cam", 4),
    ("Cable Triceps Pushdown", "Rack Cam", 3),
    ("Seated Cable Row", "Rack Cam", 3),
    ("Dumbbell Row", "Rack Cam", 3),
)


def _load_backup_sets(backup_path: Path) -> list[dict[str, Any]]:
    """Load completed logged strength sets from ArmoryFit backup for optional weight/rep lookup."""
    if not backup_path.is_file():
        return []
    try:
        doc = json.loads(backup_path.read_text(encoding="utf-8"))
    except Exception:
        return []
    out: list[dict[str, Any]] = []
    for sess in doc.get("sessions") or []:
        if not isinstance(sess, dict):
            continue
        sid = str(sess.get("id") or "")
        for ex in sess.get("exs") or []:
            if not isinstance(ex, dict):
                continue
            ex_id = str(ex.get("exId") or "")
            ex_name = str(ex.get("name") or "")
            for idx, st in enumerate(ex.get("sets") or []):
                if not isinstance(st, dict) or not st.get("done"):
                    continue
                set_at = int(st.get("at") or 0)
                w_kg = st.get("w")
                w_lb = round(float(w_kg) * 2.20462, 1) if isinstance(w_kg, (int, float)) else None
                out.append({
                    "sessionId": sid,
                    "sessionName": str(sess.get("name") or "Strength"),
                    "setId": str(st.get("id") or ""),
                    "setIdx": idx + 1,
                    "exId": ex_id,
                    "exName": ex_name,
                    "exSlug": pc.normalize_slug(ex_name),
                    "loggedReps": st.get("r"),
                    "loggedWeightKg": w_kg,
                    "loggedWeightLb": w_lb,
                    "setAtMs": set_at,
                })
    return out


def _pick_curated_clips(
    root: Path,
    *,
    gt_files: set[str],
    backup_sets: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Pick representative unreviewed clips per target upper-body exercise across dates."""
    idx_path = root / "clips" / "index.jsonl"
    if not idx_path.is_file():
        return [], {}

    by_set_id = {s["setId"]: s for s in backup_sets if s.get("setId")}
    by_ex_slug: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for bs in backup_sets:
        by_ex_slug[bs["exSlug"]].append(bs)

    candidates_by_target: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    target_map = {(ex.lower(), cam.lower()): (ex, cam, cap) for ex, cam, cap in UPPER_BATCH_TARGETS}

    for line in idx_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except Exception:
            continue
        if not isinstance(row, dict):
            continue
        fn = str(row.get("fileName") or "").strip()
        ex_name = str(row.get("exName") or "").strip()
        cam = str(row.get("camera") or "").strip()
        lan_url = str(row.get("lanUrl") or "").strip()
        if not fn or fn in gt_files or not ex_name or not lan_url:
            continue
        key = (ex_name.lower(), cam.lower())
        if key not in target_map:
            continue
        clip_path = root / lan_url.lstrip("/").replace("/", "\\")
        if not clip_path.is_file():
            continue
        dur_s = float(row.get("durationSec") or 0.0)
        if dur_s < 10.0 or dur_s > 95.0:
            continue
        day_str = clip_path.parent.name
        candidates_by_target[key].append({
            **row,
            "_clipPath": clip_path,
            "_day": day_str,
        })

    selected: list[dict[str, Any]] = []
    counts_by_ex: dict[str, int] = {}

    for ex_name, cam, limit in UPPER_BATCH_TARGETS:
        key = (ex_name.lower(), cam.lower())
        pool = sorted(
            candidates_by_target.get(key, []),
            key=lambda r: int(r.get("startMs") or 0),
            reverse=True,
        )
        # Deduplicate near-identical retakes (<20s apart) and spread across distinct dates
        dedup_pool: list[dict[str, Any]] = []
        for item in pool:
            s_ms = int(item.get("startMs") or 0)
            if any(abs(s_ms - int(prev.get("startMs") or 0)) < 20_000 for prev in dedup_pool):
                continue
            dedup_pool.append(item)

        picked: list[dict[str, Any]] = []
        seen_days: set[str] = set()
        for item in dedup_pool:
            if len(picked) >= limit:
                break
            if item["_day"] not in seen_days:
                picked.append(item)
                seen_days.add(item["_day"])
        for item in dedup_pool:
            if len(picked) >= limit:
                break
            if item not in picked:
                picked.append(item)

        picked.sort(key=lambda r: int(r.get("startMs") or 0))
        counts_by_ex[ex_name] = len(picked)
        for idx_p, item in enumerate(picked, start=1):
            set_id = str(item.get("setId") or "")
            bs = by_set_id.get(set_id) if set_id else None
            if bs is None:
                c_end = int(item.get("endMs") or 0)
                c_start = int(item.get("startMs") or 0)
                ex_slug = pc.normalize_slug(ex_name)
                best_diff = 180_000
                for cand_bs in by_ex_slug.get(ex_slug, []):
                    at_ms = int(cand_bs.get("setAtMs") or 0)
                    if at_ms <= 0:
                        continue
                    diff = min(abs(at_ms - c_end), abs(at_ms - c_start))
                    if diff < best_diff:
                        best_diff = diff
                        bs = cand_bs
            item["_matchedSet"] = bs
            item["_batchOrder"] = len(selected) + 1
            item["_exSetNum"] = idx_p
            selected.append(item)

    return selected, counts_by_ex


def build_batch(
    *,
    root: Path = nca.DEFAULT_ROOT,
    backup_dir: Path = nca.DEFAULT_BACKUP_DIR,
    slug: str = "2026-12-11-upper-cal",
    use_nvdec: bool = False,
) -> dict[str, Any]:
    """Promote existing manual trims, rebuild profiles, and emit a curated Upper-Body audit batch."""
    root = Path(root)
    promoted = pc.sync_manual_trims_to_ground_truth(root)
    prof_doc = pc.build_pose_profiles(root, save=True)

    gt_path = root / "audits" / "ground_truth_index.json"
    gt_files: set[str] = set()
    if gt_path.is_file():
        try:
            gt_raw = json.loads(gt_path.read_text(encoding="utf-8"))
            if isinstance(gt_raw, dict):
                gt_files = {
                    str(v.get("fileName") or "").strip()
                    for v in gt_raw.values()
                    if isinstance(v, dict) and v.get("fileName")
                }
        except Exception:
            gt_files = set()

    backup_sets = _load_backup_sets(backup_dir / "armory-fit-latest.json")
    picked, counts_by_ex = _pick_curated_clips(root, gt_files=gt_files, backup_sets=backup_sets)

    audits_dir = root / "audits"
    proofs_dir = audits_dir / "proofs"
    audits_dir.mkdir(parents=True, exist_ok=True)
    proofs_dir.mkdir(parents=True, exist_ok=True)

    ex_order_map: dict[str, int] = {}
    audited_sets: list[dict[str, Any]] = []
    counts = {"totalSets": 0, "ok": 0, "trimLoose": 0, "cutShort": 0, "overlap": 0, "bogus": 0, "missing": 0}
    total_dead = 0.0

    for item in picked:
        cp0: Path = item["_clipPath"]
        ex_name = str(item.get("exName") or "")
        cam0 = str(item.get("camera") or "")
        bs = item.get("_matchedSet")
        ex_id = str(item.get("exId") or (bs.get("exId") if bs else "") or pc.normalize_slug(ex_name))
        if ex_name not in ex_order_map:
            ex_order_map[ex_name] = len(ex_order_map) + 1
        ex_order = ex_order_map[ex_name]
        logged_reps = item.get("loggedReps") if item.get("loggedReps") is not None else (bs.get("loggedReps") if bs else None)

        cal_prof = pc.lookup_pose_profile(prof_doc, ex_id=ex_id, ex_name=ex_name, camera=cam0)
        res = nca.audit_single_clip(
            cp0,
            ex_id=ex_id,
            camera=cam0,
            ex_name=ex_name,
            logged_reps=logged_reps,
            use_logged_reps_prior=True,
            cal_profile=cal_prof,
            use_nvdec=use_nvdec,
        )
        status = str(res["status"])
        counts["totalSets"] += 1
        if status == "OK":
            counts["ok"] += 1
        elif status == "TRIM_LOOSE":
            counts["trimLoose"] += 1
        elif status == "CUT_SHORT":
            counts["cutShort"] += 1
        elif status == "OVERLAP":
            counts["overlap"] += 1
        else:
            counts["bogus"] += 1
        total_dead += float(res.get("leadDeadSec") or 0.0) + float(res.get("tailDeadSec") or 0.0)

        sug_rng: tuple[float, float] | None = None
        if res.get("suggestStartSec") is not None and res.get("suggestEndSec") is not None:
            sug_rng = (float(res["suggestStartSec"]), float(res["suggestEndSec"]))

        set_lbl = f"{item['_day']} · Clip #{item['_exSetNum']}"
        proof_name = f"{slug}_{cp0.stem}.jpg"
        poster_name = f"{slug}_{cp0.stem}_poster.jpg"
        title_line = f"{ex_name} ({set_lbl}) | {status}"
        if sug_rng is not None:
            title_line += f" | {sug_rng[0]:.1f}..{sug_rng[1]:.1f}s ({res.get('repsDetected', 0):g}r)"
        nca._render_proof_strip(cp0, proofs_dir / proof_name, status, title_line, suggest_range=sug_rng)
        nca._render_poster_frame(cp0, proofs_dir / poster_name, suggest_range=sug_rng)

        set_key = f"upper_cal:{cp0.name}"
        audited_sets.append({
            "sessionId": str((bs or {}).get("sessionId") or item.get("sessionId") or "upper_cal"),
            "sessionName": f"Upper Calibration ({item['_day']})",
            "exOrder": ex_order,
            "exId": ex_id,
            "exName": ex_name,
            "setId": str(item.get("setId") or (bs or {}).get("setId") or cp0.stem),
            "setKey": set_key,
            "setLabel": set_lbl,
            "status": status,
            "clipSource": "saved",
            "camera": cam0,
            "allCameras": [cam0] if cam0 else [],
            "fileName": cp0.name,
            "lanUrl": str(item.get("lanUrl") or ""),
            "autoClip": bool(item.get("autoClip", True)),
            "loggedReps": logged_reps,
            "loggedWeightKg": (bs or {}).get("loggedWeightKg"),
            "loggedWeightLb": (bs or {}).get("loggedWeightLb"),
            "setAtMs": item.get("endMs") or item.get("startMs"),
            "clipStartMs": item.get("startMs"),
            "clipEndMs": item.get("endMs"),
            "hasTape": False,
            "isUnilateral": nca._is_unilateral_ex(ex_id, ex_name),
            "proofImage": proof_name,
            "posterImage": poster_name,
            **res,
        })

    tot = max(1, counts["totalSets"])
    clean_pct = round(100.0 * counts["ok"] / tot, 1)
    report = {
        "ok": True,
        "skipped": False,
        "date": "2026-12-11",
        "generatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "elapsedSec": 0.0,
        "sessions": [{"id": "upper_cal", "name": "Upper-Body Calibration Batch"}],
        "scorecard": {
            **counts,
            "cleanRatePct": clean_pct,
            "missedAutoEvents": 0,
            "reclaimableDeadSec": round(total_dead, 1),
        },
        "needsReview": True,
        "sets": audited_sets,
        "missedAutoclips": [],
    }
    (audits_dir / f"{slug}_clip_audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    md_lines = [
        f"# Armory Upper-Body Calibration Batch — {slug}",
        f"- **Manual Trims Promoted:** {promoted} | **Golden Clips:** {prof_doc.get('goldenClips', 0)} | **Calibrated Exercises:** {prof_doc.get('calibratedExercises', 0)}",
        f"- **Curated Unreviewed Sets:** {counts['totalSets']} ({clean_pct}% clean auto-trims)",
        "",
        "| Exercise | Curated Clips | Status Breakdown |",
        "|---|---:|---|",
    ]
    for ex_name, _, _ in UPPER_BATCH_TARGETS:
        ex_rows = [r for r in audited_sets if r["exName"] == ex_name]
        st_txt = ", ".join(f"{r['status']}({r.get('repsDetected')}r)" for r in ex_rows) or "0 clips on disk"
        md_lines.append(f"| {ex_name} | {counts_by_ex.get(ex_name, 0)} | {st_txt} |")
    (audits_dir / f"{slug}_clip_audit.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    return {
        "promotedManualTrims": promoted,
        "goldenClips": prof_doc.get("goldenClips", 0),
        "calibratedExercises": prof_doc.get("calibratedExercises", 0),
        "batchSlug": slug,
        "curatedSets": len(audited_sets),
        "countsByExercise": counts_by_ex,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Build Phase 2 GT flywheel profiles & Upper-Body calibration batch.")
    ap.add_argument("--root", type=Path, default=nca.DEFAULT_ROOT)
    ap.add_argument("--backup-dir", type=Path, default=nca.DEFAULT_BACKUP_DIR)
    ap.add_argument("--slug", default="2026-12-11-upper-cal")
    ap.add_argument("--nvdec", action="store_true", help="Enable NVDEC decoding (off by default to avoid live server contention)")
    args = ap.parse_args()
    out = build_batch(root=args.root, backup_dir=args.backup_dir, slug=args.slug, use_nvdec=bool(args.nvdec))
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
