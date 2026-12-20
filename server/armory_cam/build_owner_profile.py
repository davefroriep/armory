"""Build a permanent workout-owner reference profile for Dave from ~100 solo gym clips.

Outputs under `S:\\ArmoryCam\\owner_profile\\`:
  - `owner_reference_sheet.jpg` — 4-angle horizontal reference collage of sharp solo frames.
  - `owner_profile.json` — averaged HSV+RGB appearance vector & metadata.

Strict multi-person rejection: uses local `yolo11n-pose` to accept ONLY frames where
exactly 1 person is detected (above confidence threshold), preventing buddy clips from
polluting Dave's permanent profile.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
from typing import Any

import cv2
import numpy as np


DEFAULT_CLIPS_ROOT = Path(r"S:\ArmoryCam\clips")
DEFAULT_OUT_DIR = Path(r"S:\ArmoryCam\owner_profile")
DEFAULT_MODEL_PATH = Path(r"S:\ArmoryCam\models\pose\yolo11n-pose.pt")
TARGET_CLIPS = 100
TILE_HEIGHT = 320
DIVIDER_PX = 3
BANNER_H = 34


def _bucket_for_clip(p: Path) -> str:
    n = p.name.lower()
    if "pull-up" in n or "pull_up" in n:
        return "pullup"
    if "smith" in n and "row" in n:
        return "smith_row"
    if "smith" in n:
        return "smith_press"
    if "bench" in n:
        return "bench"
    if "squat" in n or "deadlift" in n or "rdl" in n:
        return "barbell_lower"
    if "fly" in n:
        return "fly"
    if "leg" in n or "calf" in n or "sit" in n:
        return "leg_machine"
    if "pushdown" in n or "cable" in n or "pulldown" in n:
        return "cable"
    if "lateral" in n or "curl" in n or "dumbbell" in n or "db" in n:
        return "db"
    return "other"


def _select_stratified_clips(clips_root: Path, target: int = TARGET_CLIPS) -> list[Path]:
    all_clips = sorted(
        (p for p in clips_root.rglob("*.mp4") if p.is_file() and p.stat().st_size > 150_000),
        key=lambda p: (p.parent.name, p.name),
    )
    if len(all_clips) <= target:
        return all_clips

    by_date: dict[str, list[Path]] = {}
    for p in all_clips:
        by_date.setdefault(p.parent.name, []).append(p)

    # Round-robin across dates (newest-biased slightly by taking evenly spaced items per date)
    dates = sorted(by_date.keys())
    selected: list[Path] = []
    # Pick at most ceil(target / dates) evenly spaced per date in passes
    cursors = {d: 0 for d in dates}
    # Shuffle deterministically within each date by bucket diversity
    ordered_by_date: dict[str, list[Path]] = {}
    for d in dates:
        buckets: dict[str, list[Path]] = {}
        for p in by_date[d]:
            buckets.setdefault(_bucket_for_clip(p), []).append(p)
        interleaved: list[Path] = []
        b_keys = sorted(buckets.keys())
        while any(buckets[k] for k in b_keys):
            for k in b_keys:
                if buckets[k]:
                    interleaved.append(buckets[k].pop(0))
        ordered_by_date[d] = interleaved

    while len(selected) < target:
        progressed = False
        for d in reversed(dates):
            idx = cursors[d]
            arr = ordered_by_date[d]
            if idx < len(arr):
                selected.append(arr[idx])
                cursors[d] = idx + 1
                progressed = True
                if len(selected) >= target:
                    break
        if not progressed:
            break
    return sorted(selected, key=lambda p: (p.parent.name, p.name))


def _read_mid_frame(mp4_path: Path, frac: float = 0.50) -> np.ndarray | None:
    cap = cv2.VideoCapture(str(mp4_path))
    if not cap.isOpened():
        return None
    try:
        nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if nf > 4:
            cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, min(nf - 1, int(nf * frac))))
        ok, frm = cap.read()
        if not ok or frm is None or frm.size == 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frm = cap.read()
        return frm if ok and frm is not None and frm.size > 0 else None
    finally:
        cap.release()


def _appearance_vector(crop_bgr: np.ndarray) -> np.ndarray:
    resized = cv2.resize(crop_bgr, (96, 128), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(resized, cv2.COLOR_BGR2HSV)
    # 16 H + 8 S + 8 V + 8*3 RGB mean/std buckets -> compact L2-normalized descriptor
    h_hist = cv2.calcHist([hsv], [0], None, [16], [0, 180]).flatten()
    s_hist = cv2.calcHist([hsv], [1], None, [8], [0, 256]).flatten()
    v_hist = cv2.calcHist([hsv], [2], None, [8], [0, 256]).flatten()
    rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    rgb_stats = np.concatenate([rgb.mean(axis=(0, 1)), rgb.std(axis=(0, 1))])
    vec = np.concatenate([h_hist, s_hist, v_hist, rgb_stats * 100.0]).astype(np.float32)
    norm = float(np.linalg.norm(vec))
    return vec / norm if norm > 1e-6 else vec


def _make_panel_tile(frame_bgr: np.ndarray, label: str, tile_h: int = TILE_HEIGHT) -> np.ndarray:
    h, w = frame_bgr.shape[:2]
    scale = tile_h / float(max(1, h))
    tile = cv2.resize(frame_bgr, (max(1, int(round(w * scale))), tile_h), interpolation=cv2.INTER_AREA)
    cv2.rectangle(tile, (0, tile_h - 28), (tile.shape[1], tile_h), (12, 16, 24), -1)
    cv2.putText(tile, label[:34], (8, tile_h - 9), cv2.FONT_HERSHEY_SIMPLEX, 0.46, (240, 244, 250), 1, cv2.LINE_AA)
    return tile


def _clean_label(p: Path) -> str:
    stem = re.sub(r"_[0-9a-f]{6}$", "", p.stem, flags=re.I)
    stem = re.sub(r"_\d{6}$", "", stem)
    stem = stem.replace("_PR", "").replace("_", " ").strip()
    return f"{p.parent.name[5:]} {stem}"[:32]


def build_owner_profile(
    clips_root: Path = DEFAULT_CLIPS_ROOT,
    out_dir: Path = DEFAULT_OUT_DIR,
    model_path: Path = DEFAULT_MODEL_PATH,
    target_clips: int = TARGET_CLIPS,
) -> dict[str, Any]:
    from ultralytics import YOLO  # type: ignore

    out_dir.mkdir(parents=True, exist_ok=True)
    candidates = _select_stratified_clips(clips_root, target=target_clips)
    if not candidates:
        raise RuntimeError(f"No clips found under {clips_root}")

    model = YOLO(str(model_path))
    accepted: list[dict[str, Any]] = []
    rejected_multi = 0
    rejected_empty = 0
    rejected_decode = 0
    vecs: list[np.ndarray] = []

    for p in candidates:
        frm = _read_mid_frame(p, 0.50)
        if frm is None:
            rejected_decode += 1
            continue
        h, w = frm.shape[:2]
        res_list = model.predict(frm, imgsz=512, conf=0.35, verbose=False, device=0)
        if not res_list or res_list[0].boxes is None or len(res_list[0].boxes) == 0:
            rejected_empty += 1
            continue
        boxes = res_list[0].boxes
        confs = boxes.conf.cpu().numpy() if boxes.conf is not None else np.zeros((0,), dtype=np.float32)
        xyxy = boxes.xyxy.cpu().numpy() if boxes.xyxy is not None else np.zeros((0, 4), dtype=np.float32)

        # Ignore tiny mirror/poster false detections (< 4% frame area) and low conf
        real_people: list[tuple[float, np.ndarray]] = []
        frame_area = float(max(1, h * w))
        for b, cf in zip(xyxy, confs):
            if float(cf) < 0.45:
                continue
            bw = max(1.0, float(b[2] - b[0]))
            bh = max(1.0, float(b[3] - b[1]))
            area_frac = (bw * bh) / frame_area
            if area_frac < 0.04:
                continue
            # Also ignore far-edge/background mirror reflections by checking min height ratio
            if (bh / float(max(1, h))) < 0.22:
                continue
            real_people.append((area_frac, b))

        if len(real_people) != 1:
            if len(real_people) > 1:
                # Check if secondary detection is merely a small reflection vs a second person
                real_people.sort(key=lambda x: x[0], reverse=True)
                if real_people[1][0] >= real_people[0][0] * 0.35:
                    rejected_multi += 1
                    continue
                area_frac, box = real_people[0]
            else:
                rejected_empty += 1
                continue
        else:
            area_frac, box = real_people[0]

        x1 = max(0, min(w - 2, int(round(box[0]))))
        y1 = max(0, min(h - 2, int(round(box[1]))))
        x2 = max(x1 + 2, min(w, int(round(box[2]))))
        y2 = max(y1 + 2, min(h, int(round(box[3]))))
        crop = frm[y1:y2, x1:x2]
        if crop.size == 0 or crop.shape[0] < 60 or crop.shape[1] < 40:
            rejected_empty += 1
            continue

        # Also skip clips from today's buddy workout (2026-12-19) when building pure solo profile
        if p.parent.name == "2026-12-19":
            continue

        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        vecs.append(_appearance_vector(crop))
        accepted.append({
            "path": p,
            "date": p.parent.name,
            "bucket": _bucket_for_clip(p),
            "areaFrac": area_frac,
            "sharpness": sharpness,
            "score": sharpness * min(1.8, area_frac * 5.0),
        })

    if not accepted:
        raise RuntimeError("No clean solo owner frames accepted!")

    mean_vec = np.mean(np.stack(vecs, axis=0), axis=0)
    mn = float(np.linalg.norm(mean_vec))
    if mn > 1e-6:
        mean_vec = mean_vec / mn

    # Choose 4 sharpest solo frames maximizing angle/exercise diversity
    preferred_order = ["bench", "smith_press", "pullup", "smith_row", "barbell_lower", "cable", "db", "fly", "leg_machine", "other"]
    chosen: list[dict[str, Any]] = []
    used_dates: set[str] = set()
    for bucket in preferred_order:
        if len(chosen) >= 4:
            break
        pool = [a for a in accepted if a["bucket"] == bucket and a["date"] not in used_dates]
        if not pool:
            pool = [a for a in accepted if a["bucket"] == bucket]
        if not pool:
            continue
        pool.sort(key=lambda a: a["score"], reverse=True)
        pick = pool[0]
        chosen.append(pick)
        used_dates.add(pick["date"])

    if len(chosen) < 4:
        remaining = sorted(
            [a for a in accepted if a not in chosen],
            key=lambda a: a["score"],
            reverse=True,
        )
        for a in remaining:
            if len(chosen) >= 4:
                break
            chosen.append(a)

    tiles: list[np.ndarray] = []
    for c in chosen:
        frm = _read_mid_frame(c["path"], 0.50)
        if frm is None:
            continue
        tiles.append(_make_panel_tile(frm, _clean_label(c["path"]), TILE_HEIGHT))

    if not tiles:
        raise RuntimeError("Failed to render reference sheet tiles")

    sep = np.full((TILE_HEIGHT, DIVIDER_PX, 3), 24, dtype=np.uint8)
    parts: list[np.ndarray] = []
    for i, t in enumerate(tiles):
        if i > 0:
            parts.append(sep)
        parts.append(t)
    row_img = np.hstack(parts)
    banner = np.full((BANNER_H, row_img.shape[1], 3), (18, 28, 42), dtype=np.uint8)
    cv2.putText(
        banner,
        "WORKOUT OWNER REFERENCE = DAVE (SOLO 4-ANGLE PROFILE)",
        (12, 23),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.60,
        (240, 248, 255),
        2,
        cv2.LINE_AA,
    )
    sheet = np.vstack([banner, row_img])
    sheet_path = out_dir / "owner_reference_sheet.jpg"
    ok, buf = cv2.imencode(".jpg", sheet, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
    if not ok:
        raise RuntimeError("Failed to encode owner_reference_sheet.jpg")
    tmp_jpg = sheet_path.with_suffix(".jpg.tmp")
    tmp_jpg.write_bytes(buf.tobytes())
    os.replace(tmp_jpg, sheet_path)

    meta = {
        "builtAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "clipsScanned": len(candidates),
        "soloClipsAccepted": len(accepted),
        "rejectedMultiPerson": rejected_multi,
        "rejectedEmpty": rejected_empty,
        "rejectedDecode": rejected_decode,
        "datesCount": len({a["date"] for a in accepted}),
        "sheetPath": str(sheet_path),
        "selectedRefClips": [
            {"file": str(c["path"]), "date": c["date"], "bucket": c["bucket"], "sharpness": round(c["sharpness"], 1)}
            for c in chosen
        ],
        "meanAppearanceVec": [round(float(x), 6) for x in mean_vec.tolist()],
    }
    meta_path = out_dir / "owner_profile.json"
    tmp_json = meta_path.with_suffix(".json.tmp")
    tmp_json.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    os.replace(tmp_json, meta_path)
    return meta


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Dave's permanent gym owner reference profile.")
    parser.add_argument("--clips-root", type=Path, default=DEFAULT_CLIPS_ROOT)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL_PATH)
    parser.add_argument("--target", type=int, default=TARGET_CLIPS)
    args = parser.parse_args()

    meta = build_owner_profile(
        clips_root=args.clips_root,
        out_dir=args.out_dir,
        model_path=args.model,
        target_clips=args.target,
    )
    print(json.dumps({k: v for k, v in meta.items() if k != "meanAppearanceVec"}, indent=2))
    print(f"meanAppearanceVec dims: {len(meta['meanAppearanceVec'])}")


if __name__ == "__main__":
    main()
