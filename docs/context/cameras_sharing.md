# Cameras, Auto-Clip & Sharing — Subsystem Truth Card

## Active Reality
- **OptiPlex Hub:** `ArmoryCamDVR` (`192.168.1.152:8766`, `server/armory_cam/armory_cam_server.py`) runs 24/7 NVR + Security (`/#security`, 30s motion timeline, 2-view default) + Gym DVR + Wallboard relay + Room Voice + Denon (`.15`) & Fire TV Cube (`.151`) control.
- **Stations & Auto-Clip:** `Rack Cam` (`.13`), `Smith Cam` (`.14` — both Thingino `1080p H.264 High @ 6 Mbps CBR, qp_min 14, sensor.fps=24 / 24 fps ISP lock (zero 120 Hz LED beat), 60 Hz anti-flicker, stream1 off`), `Smith Wide`, `Fly Machine Cam`, `Leg Machine Cam`. `TrackPolicy` routes `primary → fallback → motion` (skipping `primary: 'none'` & `<15 s` batch check-offs, `pose_db` now runs `pose_v2` rep-cycle detection first before `db_floor`/`db_rack` fallback); `yolo11n-pose.pt` (shared CUDA FP32 cache, zero-phase 1-Euro smoothing, `loggedReps` prior + wallboard fallback, and Golden Clip self-calibration in `S:\ArmoryCam\calibration\pose_profiles.json` via `/api/calibration/profiles`) won A/B + LOO benchmarks over `yolo26n/s-pose`. **Best-in-Yellow (`Red → Yellow → Blue`):** `cut_clip` runs cubic `v360` + `h264_nvenc p6 CQ 18` (CPU fallback) + inline `5 Hz` deflicker (`min_amp5=0.12`, skipped in ~60 ms on 24 fps masters) before Blue so saved masters never swap behind Blue; background thread only mirrors to Drive.
- **Compare & Trim:** Biomechanics-first Compare PR (`v0.155`, starts paused, independent `Left`/`Right` 1-frame scrub + `Lock Here` + depth line + TV freeze); `Edit` trim (`Set Start`/`Set End`) trims all angles concurrently via `superfast` `trimSetClips` with `#vpTrimSaving` lock, RAM blob eviction, `/clips/` `Cache-Control: no-store`, and corrupted `trimStartSec >= dur` self-healing; retro scrubber via `LocalMediaServer` proxy (`v0.167`–`v0.168`).
- **Clip Export & Share Audio:** Single-clip `Share ↗` opens a zero-scroll bottom sheet (`openClipShareSheet`, auto-closes on export) that defaults silent whenever player `Sound` is unchecked (plus an explicit `Include sound` toggle) and non-destructively strips audio on Android via `Mp4Trimmer` (`_silent.mp4` cache-busting name) while keeping the saved OptiPlex/Drive clip intact.
- **Highlights & Share:** `create_workout_share` renders Option A uniform `900×1124` (`4:5` even `yuv420p` portrait, `h264_nvenc CQ 19`, `maxrate 6.5M`, `128k` AAC) with `aspect-ratio:4/5` portrait CSS; GitHub-hosted Strength highlights (per-clip `0.5x/1x/2x` pills; `.shl-sheet` pins `Publish` / `Share Link` dock to the bottom viewport while only `.shl-list` scrolls), zone-colored Cardio share cards (`v0.171`), and full-bleed Esri/OSM map-backdrop Outdoor Ruck share cards (`Light`/`Dark`/`Sat`, `Labels` privacy toggle, `HR Color`, pause-gap GPS art strokes, offline vector fallback).

## Locked Preferences & Invariants
- Undo / uncheck MUST discard auto-clipped Gym Cam video (`v0.158`).
- Show strictly **one** blue cam icon per set row (extra angles live inside Coach View); keep the empty grey dashed cam icon centered in the fixed far-right column so Reps stay left-aligned.
- Prefer `Rack Cam` whenever ~90%+ of the lift stays in frame (`Smith Wide` has a rack upright obstruction).
- Every `exId` needs `>=1` assigned cam (`rear-delt-fly` / `reverse-pec-deck` → `['Rack Cam']`, never `Fly Machine Cam`).

## Dead Ends / Retired — DO NOT RESURRECT
- No top `Play All` or global speed bar on the highlights share page (`d8fe545`).
- No `Test Cam` button in Phone Settings (`6afc48a4`).
- Never sync compare clips to raw `0:00` without independent biomechanical alignment (`v0.155`).
