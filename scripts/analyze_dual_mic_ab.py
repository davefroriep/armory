"""CLI analyzer for ArmoryClicker Dual-Mic Acoustic A/B Test clips (`D1 / D2 / D3`)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.armory_cam.dual_mic_dsp import analyze_stereo_clip, summarize_ab_clips


def default_ab_dir() -> Path:
    candidates = [
        Path(r"C:\ArmoryCamData\dual_mic_ab"),
        ROOT / "server" / "armory_cam" / "dual_mic_ab",
    ]
    for c in candidates:
        if c.is_dir():
            return c
    return candidates[0]


def main() -> int:
    ap = argparse.ArgumentParser(description="Analyze Dual-Mic A/B test WAV clips (D1 vs D2 vs D3)")
    ap.add_argument("directory", nargs="?", default=None, help="Directory holding dual_mic_ab WAV/JSON clips")
    ap.add_argument("--write-cleaned", action="store_true", help="Write *_nlms.wav outputs alongside raw stereo WAVs")
    args = ap.parse_args()

    ab_dir = Path(args.directory) if args.directory else default_ab_dir()
    if not ab_dir.is_dir():
        print(f"Directory not found: {ab_dir}")
        return 1

    wavs = sorted(p for p in ab_dir.glob("*.wav") if not p.stem.endswith("_nlms"))
    if not wavs:
        print(f"No raw stereo WAV clips found in {ab_dir}")
        return 0

    rows = []
    for w in wavs:
        meta_path = w.with_suffix(".json")
        meta = {}
        if meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        parts = w.stem.split("_")
        lid = str(meta.get("lid") or (parts[2] if len(parts) >= 3 else "unknown"))
        cond = str(meta.get("condition") or ("_".join(parts[3:]) if len(parts) >= 4 else "music_voice"))
        row = analyze_stereo_clip(w, lid=lid, condition=cond, write_cleaned_wav=args.write_cleaned)
        rows.append(row)

    print(f"Analyzed {len(rows)} clip(s) in {ab_dir}:\n")
    print(f"{'File':<34} {'Lid':<5} {'Cond':<12} {'L(dB)':>7} {'R(dB)':>7} {'L-R':>6} {'2-6k':>6} {'CohL':>6} {'NLMS':>7}")
    print("-" * 98)
    for r in rows:
        print(
            f"{r['file']:<34} {r['lid'].upper():<5} {r['condition']:<12} "
            f"{r['leftRmsDbfs']:>7.1f} {r['rightRmsDbfs']:>7.1f} {r['deltaLRDb']:>+6.1f} "
            f"{r['hfShadow2to6kDb']:>+6.1f} {r['lowNoiseCoherence']:>6.3f} {r['nlmsNoiseGainDb']:>+6.1f}dB"
        )

    summary = summarize_ab_clips(rows)
    print("\nPer-Lid Summary:")
    print(f"{'Lid':<8} {'N':>3} {'Avg L-R':>9} {'Avg 2-6k':>9} {'Avg Coh(100-600)':>17} {'Avg NLMS Gain':>14}")
    print("-" * 66)
    for lid, s in summary.items():
        print(
            f"{lid.upper():<8} {s['count']:>3} {s['avgDeltaLRDb']:>+8.2f}dB "
            f"{s['avgHfShadow2to6kDb']:>+8.2f}dB {s['avgLowNoiseCoherence']:>17.3f} {s['avgNlmsNoiseGainDb']:>+12.2f}dB"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
