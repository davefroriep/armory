# Strength UI, Wallboard & Voice — Subsystem Truth Card

## Active Reality
- **Phone App:** Native APK (`com.froriep.armoryfit`; live build rev in `rev.json` & `src/data/changelog.json`), IndexedDB `armory-fit` v2 + `localStorage`, bundled offline `What's New` changelog, holiday-compressed `phase1-disney10k` schedule (`Fri Jan 8`), auto-backup to `Documents/ArmoryFit Backup/` → DriveSync, zero-APK tweaks via `config/coach-patch.json`, `ArmoryWebView` keeps Chromium JS awake while minimized during workouts/relay.
- **Wallboard & Remote:** 32" Toshiba Fire TV (`.204`, `com.froriep.armorywallboard`) via OptiPlex `:8766/wallboard` relay + WoL/ADB auto-wake/sleep + Tailscale away-guard + standby/no-progress auto-sleep + Clicker battery pill; Two-Way Workout Remote (`/remote`, `v0.170`, `"Hey Jarvis, launch remote"`), Armory Calendar (`/calendar`, top pill on Mission Control), live Tread/Spin/Air ESP32 status pills + `/spin` BLE bridge (`cardio_nodes.py`), and native background voice/wallboard bridge (`v0.169`) so workouts run with phone screen off.
- **Room & Denon AVR Control (`v0.213`):** Shared `Room` pill + capability-driven bottom sheet (`src/room/api.ts`, `src/ui/roomSheet.ts`, `GET/POST /api/room/*`) across Home + indoor modalities (hidden when OptiPlex offline or on Outdoor Ruck): 4 canonical Denon presets (`Music 5ch` w/ blast-guard, `TV / Movie`, `Treadmill`, `Night`), real `MVMAX 80` ceiling, header Power toggle, HDMI/Wallboard controls, Matter Bridge `Gym Lights`, and dynamic `fans` slot. Live `/denon` web remote + Jarvis (`"treadmill/music/movie/night mode"`) share the exact same backend (`house_audio.py`). Strength workout start (`/api/session/start`) automatically ensures Denon is in `Music 5ch` (`MSMCH STEREO`, blast-guarded, skipped if Denon is in standby).
- **Room Voice (`room_voice.py`):** Anker PowerConf S330 uses **`Hey Jarvis`** OWW (`listenMode = "always"` for idle local room cmds w/ workout cmds idle-guarded), 130 Hz 4th-order HPF + Dual-Brain ASR (`base.en` CUDA + `Parakeet TDT v2` CPU -> `small.en` -> `Kim_Vocal_2` rescue w/ silence/bare-number veto enforcement & manual-wake parity), spoken-number `"to/or"` log parity, ElevenLabs Brian `v4` calm baritone TTS, active-exercise priority bias + `activeSet` tie-breaking, spells 3-digit gym weights (`v0.162`), `"N reps"` / `"for N"` parity (`v0.165`), amend-last-set (`v0.160`), Denon/Fire TV Cube commands (`66326e9`), and voice audit web viewer (`197b618`).

## Locked Preferences & Invariants
- **Zero-clutter UI:** NEVER show `RIR`, exercise notes, or orthopedic/form cues in Phone UI or Wallboard (pure RPE `3–10`, `%`, or `lb × reps`).
- **Boostcamp `PREV` & Universal Delta-Shift (`v0.164+`):** Strict 1:1 per-set `PREV` (extra sets blank, no single-set `Last` pill); editing weight or reps on any working set universally delta-shifts subsequent untouched working sets (`rx`, `prev`, or `carry`) across voice, phone, and remote while keeping warm-ups, anchors, logged, and user-typed sets isolated; summarize all working sets in roadmaps.
- **Unfinished Sets (`v0.39+`):** Prompt on Finish (`Do later today` / `Do tomorrow` / `Delete unfinished sets`), never auto-emit `Skipped:` lines; checkboxes stay fixed far-right.
- **Wake-word isolation:** S330 hears `Hey Jarvis` only (never `Hey Google`).

## Dead Ends / Retired — DO NOT RESURRECT
- Pixel Direct Wallboard (`:8765`, `WallboardServer.java`) is permanently removed (`v0.153`) — OptiPlex relay only.
- Dual-Mic A/B benchmark/shootout UI removed (`6afc48a4`).
- No Intervals.icu planned-event staging (removed `v0.33`; local `QueueState` is sole scheduler).
- `Hey Armory` wake word is permanently retired — **`Hey Jarvis`** only.
