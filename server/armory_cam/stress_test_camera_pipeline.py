"""Four-suite top-down / bottom-up stress test for Armory Cam, Compactor, Auto-Clip, Sharing & Self-Learning.

Suites:
  1. Static & Cross-Stack Parity Audit (UTF-8 subprocesses, camera routing parity, D002/D008/D009/D011 encoder rules)
  2. Compactor Keyframe Integrity, Concurrent File Locking & Auto-Clip Camera/Scan Optimization
  3. Real Clip Archive Replay (Missed-Clip Negative Controls, 4-Camera Trim & Peek, Real NVENC Share/Peek Build, VRAM < 3950 MiB)
  4. Self-Learning Golden Clip Archive Harvesting & Backfill Trust-Ladder Promotion/Demotion
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any

import cv2
import numpy as np

THIS_DIR = Path(__file__).resolve().parent
REPO_ROOT = THIS_DIR.parents[1]
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

import armory_cam_server as acs  # noqa: E402
import backfill_manager as bm  # noqa: E402
import lift_detector as ld  # noqa: E402
import bar_tracker as bt  # noqa: E402
import nightly_clip_audit as nca  # noqa: E402
import nightly_motion_compactor as nmc  # noqa: E402
import pose_calibration as pc  # noqa: E402

CAM_ROOT = Path(r"S:\ArmoryCam")
RAW247_ROOT = Path(r"S:\ArmoryCam_Raw247")
VRAM_CEIL_MIB = 3950


def _nvidia_vram_used_mib() -> int:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        return int(out.strip().splitlines()[0])
    except Exception:
        return 0


def _ffprobe_stream_info(mp4_path: Path) -> dict[str, Any]:
    fp = acs.resolve_tool_bin("ffprobe", "ARMORY_CAM_FFPROBE")
    out = subprocess.check_output(
        [
            fp,
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,codec_name,width,height,pix_fmt:format=duration",
            "-of",
            "json",
            str(mp4_path),
        ],
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
    )
    doc = json.loads(out)
    vstream = next((s for s in doc.get("streams", []) if s.get("codec_type") == "video"), {})
    dur = float((doc.get("format") or {}).get("duration") or 0.0)
    return {
        "codec": vstream.get("codec_name"),
        "width": int(vstream.get("width") or 0),
        "height": int(vstream.get("height") or 0),
        "pix_fmt": vstream.get("pix_fmt"),
        "duration": dur,
    }


def _make_dummy_service(root: Path, *, with_cams: bool = True) -> acs.ArmoryCamService:
    svc = acs.ArmoryCamService(
        root_dir=root,
        voice_autostart=False,
        share_publish_enabled=False,
        drive_backup_dir="",
    )
    if with_cams:
        svc.cameras = [
            acs.CameraConfig(
                name="Rack Cam",
                slug="rack_cam",
                rtsp_url="rtsp://127.0.0.1/rack",
                enabled=True,
                crop=(0.3157, 0.1198, 0.7837, 1.0),
                motion_threshold=2.2,
            ),
            acs.CameraConfig(
                name="Smith Cam",
                slug="smith_cam",
                rtsp_url="rtsp://127.0.0.1/smith",
                enabled=True,
                crop=(0.3028, 0.0, 0.7562, 1.0),
                motion_threshold=2.2,
            ),
            acs.CameraConfig(
                name="Fly Machine Cam",
                slug="fly_machine_cam",
                rtsp_url="rtsp://127.0.0.1/rack",
                source_slug="rack_cam",
                enabled=True,
                crop=(0.0, 0.3578, 0.2203, 0.9025),
                motion_threshold=2.2,
            ),
            acs.CameraConfig(
                name="Leg Machine Cam",
                slug="leg_machine_cam",
                rtsp_url="rtsp://127.0.0.1/smith",
                source_slug="smith_cam",
                enabled=True,
                crop=(0.6263, 0.2206, 0.8746, 0.6817),
                motion_threshold=2.2,
            ),
        ]
    return svc


# ---------------------------------------------------------------------------
# Suite 1: Static & Cross-Stack Parity Audit
# ---------------------------------------------------------------------------

def run_suite_1_static_and_parity() -> dict[str, Any]:
    # 1. Zero text=True/universal_newlines=True subprocess calls missing encoding= in runtime files
    bad_subproc: list[str] = []
    for py in sorted(THIS_DIR.glob("*.py")):
        if py.name.startswith("test_"):
            continue
        src = py.read_text(encoding="utf-8")
        for m in re.finditer(r"subprocess\.(?:run|Popen|check_output)\s*\(", src):
            start = m.start()
            depth = 0
            end = start
            for idx in range(m.end() - 1, len(src)):
                ch = src[idx]
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        end = idx + 1
                        break
            call_txt = src[start:end]
            if ("text=True" in call_txt or "universal_newlines=True" in call_txt) and "encoding=" not in call_txt:
                ln = src[:start].count("\n") + 1
                bad_subproc.append(f"{py.name}:L{ln}")
    assert not bad_subproc, f"Subprocess text=True without encoding=: {bad_subproc}"

    # 2. Cross-stack camera routing parity against real TypeScript defaultCamsForExercise via esbuild + Node
    esbuild_js = REPO_ROOT / "node_modules" / "esbuild" / "lib" / "main.js"
    ts_probe = r"""
const path = require('path');
const esbuild = require(process.argv[1]);
const repo = process.argv[2];
const bundle = esbuild.buildSync({
  stdin: {
    contents: `
      export { LIBRARY } from './src/lifts/library.ts';
      export { defaultCamsForExercise } from './src/lifts/logic.ts';
    `,
    resolveDir: repo,
    loader: 'ts',
  },
  bundle: true,
  platform: 'node',
  format: 'cjs',
  write: false,
});
const mod = { exports: {} };
new Function('module', 'exports', 'require', bundle.outputFiles[0].text)(mod, mod.exports, require);
const out = {};
for (const ex of mod.exports.LIBRARY) {
  out[ex.id] = { name: ex.name, cam: mod.exports.defaultCamsForExercise(ex)[0] };
}
process.stdout.write(JSON.stringify(out));
"""
    node_res = subprocess.run(
        ["node", "-e", ts_probe, str(esbuild_js), str(REPO_ROOT)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
    )
    assert node_res.returncode == 0, f"TS camera parity runner failed: {node_res.stderr}"
    ts_map: dict[str, dict[str, str]] = json.loads(node_res.stdout)
    assert len(ts_map) >= 90, f"Expected full TS library, got {len(ts_map)}"

    mismatches: list[str] = []
    banned_cams = {"smith wide", "fly machine", "leg machine"}
    for ex_id, info in ts_map.items():
        py_cam = nca._default_camera_for_ex(ex_id, info["name"])
        if py_cam.lower() in banned_cams:
            mismatches.append(f"{ex_id}: banned camera {py_cam}")
        # Leg curl/extension & pec-deck/fly check cleanly; chest-support/dumbbell fly stays on Rack Cam
        if py_cam != info["cam"]:
            mismatches.append(f"{ex_id} ({info['name']}): py={py_cam!r} vs ts={info['cam']!r}")
    assert not mismatches, f"Camera parity mismatches: {mismatches[:8]}"
    assert nca._default_camera_for_ex("c-mwvgpumaysu", "Leg machine sit up") == "Leg Machine Cam"

    # 3. Verify settled D002 / D008 / D009 / D011 quality specs
    ff = acs.resolve_tool_bin("ffmpeg", "ARMORY_FFMPEG")
    best_args, best_nv = acs.build_h264_video_enc_args(ff, quality="best", force_cpu=False)
    pseg_args, pseg_nv = acs.build_h264_video_enc_args(ff, quality="peekseg", force_cpu=False)
    shr_args, shr_nv = acs.build_h264_video_enc_args(ff, quality="share", force_cpu=False)
    peek_args, peek_nv = acs.build_h264_video_enc_args(ff, quality="peek", force_cpu=False)
    assert best_nv and pseg_nv and shr_nv and peek_nv, "Expected NVENC enabled on GTX 1650"
    assert "-cq" in best_args and best_args[best_args.index("-cq") + 1] == "15", f"best={best_args}"
    assert "-cq" in pseg_args and pseg_args[pseg_args.index("-cq") + 1] == "10", f"peekseg={pseg_args}"
    assert "-cq" in shr_args and shr_args[shr_args.index("-cq") + 1] == "17", f"share={shr_args}"
    assert "-maxrate" in shr_args and shr_args[shr_args.index("-maxrate") + 1] in ("10M", "10000k"), f"share={shr_args}"
    assert "-bufsize" in shr_args and shr_args[shr_args.index("-bufsize") + 1] in ("20M", "20000k"), f"share={shr_args}"
    assert "-cq" in peek_args and peek_args[peek_args.index("-cq") + 1] == "17", f"peek={peek_args}"
    assert "-maxrate" in peek_args and peek_args[peek_args.index("-maxrate") + 1] in ("10M", "10000k"), f"peek={peek_args}"
    assert (acs.SHARE_PORTRAIT_W, acs.SHARE_PORTRAIT_H) == (900, 1124)
    assert (acs.SHARE_PEEK_W, acs.SHARE_PEEK_H) == (900, 1124)

    return {
        "pythonRuntimeFilesClean": True,
        "tsLibraryExercisesChecked": len(ts_map),
        "cameraMismatches": 0,
        "encoderTiersVerified": ["best(p7/CQ15)", "peekseg(p7/CQ10)", "share+peek(p7/CQ17/10M/900x1124)"],
    }


# ---------------------------------------------------------------------------
# Suite 2: Compactor Keyframe Integrity, Locking & Auto-Clip Routing
# ---------------------------------------------------------------------------

def run_suite_2_compactor_locking_autoclip() -> dict[str, Any]:
    ff = acs.resolve_tool_bin("ffmpeg", "ARMORY_FFMPEG")
    # 1. Real 2:00 AM raw chunk scan must yield 0 false motion windows
    chunks = sorted((RAW247_ROOT / "rack_cam").glob("raw_*_020*.ts"))
    if not chunks:
        chunks = sorted((RAW247_ROOT / "rack_cam").glob("raw_*.ts"))
    assert chunks, f"No raw chunks found under {RAW247_ROOT / 'rack_cam'}"
    ch_path = chunks[0]
    s_ms = nmc.parse_raw_chunk_start_ms(ch_path) or int(time.time() * 1000)
    frames = nmc._decode_chunk_keyframes(ch_path, ff, use_cuda=True)
    assert len(frames) >= 20, f"Too few keyframes decoded from {ch_path.name}: {len(frames)}"
    cam_v = acs.CameraConfig(name="Rack Cam", slug="rack_cam", rtsp_url="rtsp://x", motion_threshold=2.2)
    ch_desc = {"path": ch_path, "startMs": s_ms, "endMs": s_ms + 300_000, "durationSec": 300.0, "hasAudio": False}
    samples = nmc._score_chunk_frames(ch_desc, frames, [cam_v], full_frame_only=True)
    max_e = max((float(x["energy"]) for x in samples), default=0.0)
    assert max_e < 2.0, f"Unexpected fake energy in quiet chunk {ch_path.name}: maxE={max_e}"
    quiet_wins = nmc.build_motion_windows(samples, [], day_start_ms=s_ms, day_end_ms=s_ms + 300_000)
    assert len(quiet_wins) == 0, f"False motion windows in quiet chunk {ch_path.name}: {quiet_wins}"

    # Verify seam-edge 1.7 glitch next to quiet interior bin is suppressed, while real motion still triggers
    h, w = nmc.SCAN_FRAME_H, nmc.SCAN_FRAME_W
    synth_frames = [np.zeros((h, w, 3), dtype=np.uint8) for _ in range(16)]
    # Make frame 0 bright noise so bin 0 vs bin 1 seam gets ~1.6 energy, then quiet, then real burst frames 8..13
    synth_frames[0][10:55, 10:55] = 180
    for k in range(8, 14):
        synth_frames[k][20:140, (k - 7) * 35 : (k - 7) * 35 + 60] = 255
    s_synth = nmc._score_chunk_frames(
        {"path": ch_path, "startMs": 1_700_000_000_000, "endMs": 1_700_000_032_000},
        synth_frames,
        [cam_v],
        full_frame_only=True,
    )
    assert float(s_synth[0]["energy"]) < 0.75, f"Edge glitch not suppressed: {s_synth[0]}"
    assert any(float(x["energy"]) > 5.0 for x in s_synth), f"Real synthetic motion lost: {s_synth}"

    # 2. Concurrent WallboardRelay standby/html writes (16 threads x 100 writes = 1600 atomic replaces)
    with tempfile.TemporaryDirectory(prefix="armory_cam_st2_") as td:
        td_p = Path(td)
        hub = acs.WallboardRelay(td_p)
        errs: list[str] = []

        def _hammer(tid: int) -> None:
            for it in range(100):
                try:
                    hub._save_standby_schedule(
                        "2026-12-15",
                        f"W{tid}",
                        [{"kind": "lift", "title": f"Upper {it}"}],
                    )
                    if it % 4 == 0:
                        hub.save_uploaded_html(f"<!doctype html><html><body>v{tid}-{it}</body></html>")
                except Exception as exc:
                    errs.append(f"t{tid}#{it}: {type(exc).__name__}: {exc}")

        with ThreadPoolExecutor(max_workers=16) as pool:
            list(pool.map(_hammer, range(16)))
        assert not errs, f"Concurrent WallboardHub write errors: {errs[:5]}"
        assert json.loads(hub.standby_cache_path.read_text(encoding="utf-8")).get("ymd") == "2026-12-15"
        assert "<!doctype html>" in hub.cache_html_path.read_text(encoding="utf-8").lower()

        # 3. auto_clip_recent camera fallback skipping retired "Smith Wide" + full_pose_checked optimization
        svc = _make_dummy_service(td_p)
        calls: list[dict[str, Any]] = []
        cut_cams: list[list[str]] = []

        # Seed fake scan encode & session samples so _scan_window exercises full_pose_checked
        fake_scan = td_p / "previews" / "dummy.mp4"
        fake_scan.parent.mkdir(parents=True, exist_ok=True)
        fake_scan.write_bytes(b"\x00" * 2048)

        def _fake_encode(cam_cfg: Any, sid: str, s_ms_i: int, e_ms_i: int, out_p: Path, *, scan_fps: float = 24.0) -> bool:
            out_p.write_bytes(b"\x00" * 2048)
            return True

        def _fake_det(method: str, **kw: Any) -> tuple[int, int] | None:
            calls.append({"method": method, "cam": kw["cam_cfg"].name, "full_pose_checked": kw.get("full_pose_checked", False)})
            if method == "motion":
                return (kw["win_s"] + 10_000, kw["win_e"] - 5_000)
            return None

        def _fake_cut(**kw: Any) -> list[dict[str, Any]]:
            cut_cams.append(list(kw.get("cameras") or []))
            return [{"ok": True, "fileName": "Pull_Up_190000_abc.mp4", "lanUrl": "/clips/2026-12-15/Pull_Up_190000_abc.mp4", "camera": kw["cameras"][0], "durationSec": 20}]

        svc._encode_smart_scan_clip = _fake_encode  # type: ignore[method-assign]
        # Verify ArmoryCamService._detect_window_for_method is kept only when checking real _scan_window behavior
        # So test directly:
        now_ms = int(time.time() * 1000)
        # First test full _detect_window_for_method full_pose_checked skip
        svc.session_samples = lambda sid, **kw: [  # type: ignore[method-assign]
            {"camera": "Rack Cam", "startMs": now_ms - 80_000, "endMs": now_ms - 5_000, "energy": 25.0}
        ]
        # Test skipped full-window duplicate YOLO when motion burst spans >70% of window
        orig_det_lift = acs.detect_lift_bounds_in_video
        yolo_calls = 0

        def _spy_det_lift(*a: Any, **k: Any) -> Any:
            nonlocal yolo_calls
            yolo_calls += 1
            return None

        acs.detect_lift_bounds_in_video = _spy_det_lift
        try:
            res_skip = svc._detect_window_for_method(
                "motion",
                session_id="s1",
                cam_cfg=svc._find_camera("Rack Cam"),
                win_s=now_ms - 90_000,
                win_e=now_ms,
                set_at_ms=now_ms - 3_000,
                shared_scan_path=fake_scan,
                full_pose_checked=True,
            )
            assert res_skip is None and yolo_calls == 0, f"Expected skip without duplicate YOLO, got {res_skip}, calls={yolo_calls}"
        finally:
            acs.detect_lift_bounds_in_video = orig_det_lift

        # Test camera resolution skipping Smith Wide -> Smith Cam
        svc._detect_window_for_method = _fake_det  # type: ignore[method-assign]
        svc.cut_clips_multi_dedup = _fake_cut  # type: ignore[method-assign]
        res_ac = svc.auto_clip_recent(
            session_id="s1",
            ex_name="Pull-Up",
            set_at_ms=now_ms,
            set_id="set_pullup",
            cameras=["Smith Wide", "Smith Cam"],
            track_policy={"primary": "pose_v2", "fallback": "motion"},
        )
        assert res_ac.get("ok") and not res_ac.get("skipped"), f"Expected clip save, got {res_ac}"
        assert calls and all(c["cam"] == "Smith Cam" for c in calls), f"Wrong camera scanned: {calls}"
        assert cut_cams == [["Smith Cam"]], f"Retired camera leaked into cut: {cut_cams}"

    return {
        "quietChunk": ch_path.name,
        "quietChunkKeyframes": len(frames),
        "quietChunkMaxEnergy": round(max_e, 3),
        "concurrentHubWrites": 1600,
        "retiredCamSkippedTo": "Smith Cam",
        "duplicateYoloSkipped": True,
    }


# ---------------------------------------------------------------------------
# Suite 3: Real Clip Archive Replay, Trim, Peek & Real Share/Peek NVENC Build
# ---------------------------------------------------------------------------

def run_suite_3_real_archive_and_share() -> dict[str, Any]:
    vram_peak = _nvidia_vram_used_mib()
    profs = pc.load_pose_profiles(CAM_ROOT)
    assert int(profs.get("goldenClips") or 0) > 0, "Expected populated pose_profiles.json"

    # 1. Negative control on missed_autoclips/*.mp4: must yield 0 bogus lift bounds
    missed_dir = CAM_ROOT / "audits" / "missed_autoclips"
    missed_mp4s = sorted(missed_dir.glob("*.mp4")) if missed_dir.is_dir() else []
    bogus_missed: list[str] = []
    for mp4 in missed_mp4s:
        is_lat = "lat_pulldown" in mp4.name.lower()
        station = "cable_stack" if is_lat else "chest_fly_cam"
        ex_name = "Lat Pulldown" if is_lat else "Chest Fly Machine"
        cam_name = "Rack Cam" if is_lat else "Fly Machine Cam"
        cal = pc.lookup_pose_profile(profs, ex_name=ex_name, camera=cam_name)
        st = bt.detect_station_sets_for_video(mp4, station, use_nvdec=True)
        po = ld.detect_lift_bounds_in_video(mp4, sample_hz=2.5, cal_profile=cal)
        vram_peak = max(vram_peak, _nvidia_vram_used_mib())
        if st or po:
            bogus_missed.append(f"{mp4.name}: st={st} po={po}")
    assert not bogus_missed, f"Bogus detections on empty missed clips: {bogus_missed}"

    # 2. Pick stratified real workout clips across all 4 cameras from recent clip days
    svc_ro = _make_dummy_service(CAM_ROOT, with_cams=True)
    idx_rows = [
        json.loads(ln)
        for ln in (CAM_ROOT / "clips" / "index.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    sample_targets: list[tuple[str, str, dict[str, Any]]] = []
    wanted = [
        ("Rack Cam", "Barbell|Bench|Squat|Deadlift"),
        ("Rack Cam", "Lat Pulldown|Pushdown|Row"),
        ("Smith Cam", "Smith|Pull-Up"),
        ("Fly Machine Cam", "Fly"),
        ("Leg Machine Cam", "Leg|Sit"),
    ]
    for cam_want, pat in wanted:
        rx = re.compile(pat, re.IGNORECASE)
        for row in reversed(idx_rows):
            if str(row.get("camera") or "") == cam_want and rx.search(str(row.get("exName") or "")):
                p, _, _ = svc_ro._resolve_clip_file(str(row.get("lanUrl") or ""), str(row.get("fileName") or ""))
                if p is not None and p.is_file() and p.stat().st_size > 100_000:
                    sample_targets.append((cam_want, str(p), row))
                    break
    assert len(sample_targets) >= 4, f"Need >=4 real camera sample clips, found {len(sample_targets)}"

    trim_checked = 0
    peek_checked = 0
    peek_items_for_share: list[dict[str, Any]] = []
    for _cam_w, p_str, row in sample_targets:
        clip_p = Path(p_str)
        tr, tr_code = svc_ro.auto_trim_clip(
            lan_url=str(row.get("lanUrl") or ""),
            file_name=clip_p.name,
            camera=str(row.get("camera") or ""),
            ex_name=str(row.get("exName") or ""),
        )
        assert tr_code == 200 and tr.get("ok"), f"auto_trim failed on {clip_p.name}: {tr}"
        assert 0.0 <= float(tr["startSec"]) < float(tr["endSec"]) <= float(tr["durationSec"]) + 0.05
        trim_checked += 1

        pw, pw_code = svc_ro.suggest_rep_windows({
            "repCount": 3,
            "items": [{
                "key": clip_p.name,
                "lanUrl": str(row.get("lanUrl") or ""),
                "fileName": clip_p.name,
                "exName": str(row.get("exName") or ""),
                "exId": str(row.get("exId") or ""),
                "camera": str(row.get("camera") or ""),
                "loggedReps": row.get("loggedReps") or 8,
            }],
        })
        assert pw_code == 200 and pw.get("ok") and pw.get("items"), f"suggest_rep_windows failed: {pw}"
        it0 = pw["items"][0]
        assert it0.get("ok") and it0.get("suggested"), f"Invalid rep window on {clip_p.name}: {it0}"
        sug = it0["suggested"]
        assert 0.0 <= float(sug["startSec"]) < float(sug["endSec"]) <= float(it0["clipDurSec"]) + 0.05
        peek_checked += 1
        if len(peek_items_for_share) < 2:
            peek_items_for_share.append({
                "exName": str(row.get("exName") or "Lift"),
                "subLabel": f"Set {len(peek_items_for_share) + 1}",
                "loadLabel": "Test",
                "lanUrl": f"/clips/2026-12-11/{clip_p.name}",
                "fileName": clip_p.name,
                "trimStartSec": float(sug["startSec"]),
                "trimEndSec": min(float(sug["startSec"]) + 4.5, float(sug["endSec"])),
            })
        vram_peak = max(vram_peak, _nvidia_vram_used_mib())

    # 3. End-to-end NVENC Highlights + Peek Share build inside isolated temp root
    with tempfile.TemporaryDirectory(prefix="armory_share_st3_") as td:
        td_p = Path(td)
        clip_dest = td_p / "clips" / "2026-12-11"
        clip_dest.mkdir(parents=True, exist_ok=True)
        for _cw, p_str, _r in sample_targets[:2]:
            shutil.copy2(p_str, clip_dest / Path(p_str).name)
        svc_iso = _make_dummy_service(td_p, with_cams=False)
        for mode in ("highlights", "peek"):
            res_s, code_s = svc_iso.create_workout_share({
                "sessionId": "stress_test_sess",
                "title": f"Stress {mode.title()}",
                "shareMode": mode,
                "peekRepCount": 3,
                "includeAudio": False,
                "publish": False,
                "items": peek_items_for_share,
            })
            assert code_s == 200 and res_s.get("ok"), f"Share build ({mode}) failed: {res_s}"
            slug = str(res_s["slug"])
            share_dir = td_p / "shares" / slug
            assert (share_dir / "index.html").is_file(), f"Missing share HTML for {mode}"
            if mode == "peek":
                mp4s = [share_dir / "clips" / "peek_reel.mp4"]
            else:
                mp4s = sorted((share_dir / "clips").glob("*.mp4"))
            assert mp4s and all(p.is_file() for p in mp4s), f"Missing output MP4s for {mode}: {mp4s}"
            for out_mp4 in mp4s:
                info = _ffprobe_stream_info(out_mp4)
                assert info["codec"] == "h264", f"Bad codec: {info}"
                assert (info["width"], info["height"]) == (900, 1124), f"Bad portrait size: {info}"
                assert info["pix_fmt"] == "yuv420p", f"Bad pix_fmt: {info}"
                assert info["duration"] > 1.0, f"Too short: {info}"
            vram_peak = max(vram_peak, _nvidia_vram_used_mib())

    assert vram_peak < VRAM_CEIL_MIB, f"VRAM ceiling breached: {vram_peak} >= {VRAM_CEIL_MIB} MiB"
    return {
        "missedNegativeControls": len(missed_mp4s),
        "realClipsTrimmed": trim_checked,
        "realClipsPeeked": peek_checked,
        "shareModesBuilt": ["highlights", "peek"],
        "peakVramMib": vram_peak,
    }


# ---------------------------------------------------------------------------
# Suite 4: Self-Learning Calibration & Backfill Trust-Ladder Stress
# ---------------------------------------------------------------------------

def run_suite_4_learning_and_trust_ladder() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="armory_learn_st4_") as td:
        root = Path(td)
        # 1. lookup_pose_profile wildcard cross-camera safety
        fake_doc = {
            "version": 1,
            "goldenClips": 4,
            "profiles": {
                "lat-pulldown|rack-cam": {
                    "sampleCount": 3,
                    "active": True,
                    "dominantChannels": ["elbow_ang"],
                    "stationCx": 0.55,
                    "stationCxTol": 0.10,
                    "medBh": 0.54,
                    "repPeriodSec": 2.4,
                },
                "lat-pulldown|*": {
                    "sampleCount": 3,
                    "active": True,
                    "dominantChannels": ["elbow_ang"],
                    "stationCx": 0.55,
                    "stationCxTol": 0.10,
                    "medBh": 0.54,
                    "repPeriodSec": 2.4,
                },
            },
        }
        exact = pc.lookup_pose_profile(fake_doc, ex_id="lat-pulldown", camera="Rack Cam")
        assert exact is not None and exact["stationCx"] == 0.55 and not exact.get("wildcardCameraFallback")
        other_cam = pc.lookup_pose_profile(fake_doc, ex_id="lat-pulldown", camera="Smith Cam")
        assert other_cam is not None
        assert other_cam["stationCx"] is None and other_cam["medBh"] is None
        assert other_cam.get("wildcardCameraFallback") is True
        assert other_cam["dominantChannels"] == ["elbow_ang"] and other_cam["repPeriodSec"] == 2.4

        # 2. harvest_verified_audit_clips gates + bucket cap + sacred human labels
        clips_dir = root / "clips" / "2026-12-15"
        clips_dir.mkdir(parents=True, exist_ok=True)
        ff = acs.resolve_tool_bin("ffmpeg", "ARMORY_FFMPEG")
        # Create one fast valid tiny MP4 and copy it across synthetic clip names
        seed_mp4 = clips_dir / "seed.mp4"
        subprocess.run(
            [ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=64x64:r=24:d=2.0", "-c:v", "libx264", "-preset", "ultrafast", str(seed_mp4)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", check=True, timeout=20,
        )
        rows = []
        for idx in range(12):
            fn = f"Bench_{idx:02d}.mp4"
            shutil.copy2(seed_mp4, clips_dir / fn)
            rows.append({
                "status": "OK",
                "fileName": fn,
                "camera": "Rack Cam",
                "exId": "barbell-bench-press",
                "exName": "Barbell Bench Press",
                "setKey": f"s:ex:{idx}",
                "loggedReps": 8,
                "repsDetected": 8.0,
                "leadDeadSec": 1.0,
                "tailDeadSec": 1.0,
                "clipDurSec": 18.0,
            })
        # Also include bad rows that must be rejected, plus a manual_trim row that must not be overwritten
        for fn, st_name, lr, dr, ld_s in [
            ("Loose.mp4", "TRIM_LOOSE", 8, 8.0, 1.0),
            ("Mismatch.mp4", "OK", 8, 5.0, 1.0),
            ("Bogus.mp4", "BOGUS_NON_LIFT", 8, 8.0, 1.0),
            ("DeadLead.mp4", "OK", 8, 8.0, 3.8),
            ("ManualSacred.mp4", "OK", 8, 8.0, 1.0),
        ]:
            shutil.copy2(seed_mp4, clips_dir / fn)
            rows.append({
                "status": st_name,
                "fileName": fn,
                "camera": "Rack Cam",
                "exId": "barbell-bench-press",
                "exName": "Barbell Bench Press",
                "setKey": f"s:bad:{fn}",
                "loggedReps": lr,
                "repsDetected": dr,
                "leadDeadSec": ld_s,
                "tailDeadSec": 1.0,
                "clipDurSec": 18.0,
            })
        seed_mp4.unlink(missing_ok=True)
        pc.promote_manual_trim_to_ground_truth(
            root,
            file_name="ManualSacred.mp4",
            clip_path=clips_dir / "ManualSacred.mp4",
            date_str="2026-12-15",
            ex_id="barbell-bench-press",
            ex_name="Barbell Bench Press",
            camera="Rack Cam",
            logged_reps=8,
            trim_start_sec=0.0,
            trim_end_sec=2.0,
        )
        added = pc.harvest_verified_audit_clips(
            root,
            {"skipped": False, "date": "2026-12-15", "sets": rows},
            max_auto_per_bucket=8,
        )
        assert added == 12, f"Expected 12 OK exact-rep clips harvested (pre-cap), got {added}"
        gt_idx = json.loads((root / "audits" / "ground_truth_index.json").read_text(encoding="utf-8"))
        auto_keys = [k for k, v in gt_idx.items() if v.get("source") == "auto_verified"]
        assert len(auto_keys) == 8, f"Expected bucket cap=8 auto_verified, got {len(auto_keys)}"
        assert "manual_trim|ManualSacred.mp4" in gt_idx
        assert gt_idx["manual_trim|ManualSacred.mp4"]["source"] == "manual_trim"
        assert "auto_verified|Loose.mp4" not in gt_idx
        assert "auto_verified|Mismatch.mp4" not in gt_idx
        assert "auto_verified|Bogus.mp4" not in gt_idx
        assert "auto_verified|DeadLead.mp4" not in gt_idx

        # 3. Backfill 10-hit trust ladder promotion -> auto, then single criticize -> instant demotion + GT cleanup
        svc_stub = _make_dummy_service(root, with_cams=False)

        def _fake_cut_multi(**kw: Any) -> list[dict[str, Any]]:
            fn_out = f"Backfill_{datetime.now().strftime('%H%M%S')}_{kw.get('extra_meta', {}).get('setId', 's')}.mp4"
            p_out = root / "clips" / "2026-12-15" / fn_out
            p_out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(clips_dir / "ManualSacred.mp4", p_out)
            return [{
                "ok": True,
                "fileName": fn_out,
                "lanUrl": f"/clips/2026-12-15/{fn_out}",
                "camera": kw["cameras"][0],
                "durationSec": 2,
                "startMs": kw["start_ms"],
                "endMs": kw["end_ms"],
                "hasAudio": False,
            }]

        svc_stub.cut_clips_multi = _fake_cut_multi  # type: ignore[method-assign]
        slug = "2026-12-15"
        audit_sets = []
        for k in range(11):
            sk = f"sess1:ex1:set{k}"
            audit_sets.append({
                "sessionId": "sess1",
                "exId": "barbell-bench-press",
                "exName": "Barbell Bench Press",
                "setId": f"set{k}",
                "setKey": sk,
                "setLabel": f"S{k+1}",
                "status": "OK",
                "camera": "Rack Cam",
                "loggedReps": 8,
                "repsDetected": 8,
                "backfill": {
                    "state": "staged",
                    "method": "marker_bar",
                    "cameras": ["Rack Cam"],
                    "autoStartMs": 1_700_000_000_000 + k * 60_000,
                    "autoEndMs": 1_700_000_018_000 + k * 60_000,
                },
            })
        (root / "audits" / f"{slug}_clip_audit.json").write_text(
            json.dumps({"ok": True, "date": slug, "sets": audit_sets}),
            encoding="utf-8",
        )
        for k in range(9):
            ap = bm.approve_backfill_set(root, svc_stub, slug, f"sess1:ex1:set{k}", verdicts=["clean"])
            assert ap["ok"] and ap["cleanHit"] is True
            assert ap["trust"]["mode"] == "review"
        ap10 = bm.approve_backfill_set(root, svc_stub, slug, "sess1:ex1:set9", verdicts=["clean"])
        assert ap10["ok"] and ap10["trust"]["mode"] == "auto" and ap10["trust"]["cleanStreak"] == 10

        # Confirm backfill approval promoted into ground_truth_index.json
        gt_after = json.loads((root / "audits" / "ground_truth_index.json").read_text(encoding="utf-8"))
        assert any(v.get("source") == "backfill_approved" for v in gt_after.values()), "Backfill approval missing from GT"

        # Criticize set9 -> instant demotion back to review + undo attach + GT unlearned
        cr = bm.criticize_backfill_set(root, svc_stub, slug, "sess1:ex1:set9", reasons=["wrong_set"], notes="false positive")
        assert cr["ok"] and cr["trust"]["mode"] == "review" and cr["trust"]["cleanStreak"] == 0
        gt_unlearned = json.loads((root / "audits" / "ground_truth_index.json").read_text(encoding="utf-8"))
        fn_crit = ap10["clips"][0]["fileName"]
        assert not any(v.get("fileName") == fn_crit for v in gt_unlearned.values()), "Criticized backfill clip remained in GT!"

    return {
        "wildcardCrossCamSafe": True,
        "harvestedAutoCap": 8,
        "sacredManualTrimPreserved": True,
        "trustLadderPromotedAt": 10,
        "criticizeDemotedAndUnlearned": True,
    }


def main() -> int:
    t_all = time.perf_counter()
    suites = [
        ("Suite 1: Static & Cross-Stack Parity", run_suite_1_static_and_parity),
        ("Suite 2: Compactor, Concurrency & Auto-Clip", run_suite_2_compactor_locking_autoclip),
        ("Suite 3: Real Archive Replay, Peek & Share Build", run_suite_3_real_archive_and_share),
        ("Suite 4: Self-Learning & Trust Ladder", run_suite_4_learning_and_trust_ladder),
    ]
    results: dict[str, Any] = {}
    passed = 0
    for name, fn in suites:
        t0 = time.perf_counter()
        print(f"Running {name}...", flush=True)
        try:
            res = fn()
            dt = round(time.perf_counter() - t0, 2)
            results[name] = {"ok": True, "elapsedSec": dt, **res}
            passed += 1
            print(f"[PASS] {name} ({dt}s): {json.dumps(res)}", flush=True)
        except Exception as exc:
            dt = round(time.perf_counter() - t0, 2)
            results[name] = {"ok": False, "elapsedSec": dt, "error": f"{type(exc).__name__}: {exc}"}
            print(f"[FAIL] {name} ({dt}s): {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            raise
    print(f"\nALL {passed}/{len(suites)} SUITES PASSED in {time.perf_counter() - t_all:.2f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
