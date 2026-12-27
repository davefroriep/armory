# Armory Fit (`N:\Documents\Antigravity\Strength and Conditioning`)

- **APK Only:** Native Android `.apk` (`com.froriep.armoryfit`), never GitHub Pages PWA (`https://github.com/davefroriep/armory/releases/latest/download/armory-fit.apk`).
- **One App — Shared Runtime & UX Parity Invariant:** Runtime plumbing (`src/workout/keepAlive.ts`, `src/ble/link.ts`, `WorkoutForegroundService.java`: keep-awake, foreground service, wake/Wi-Fi locks, BLE resilience, native telemetry tap, wallboard, chimes) AND shared workout UX upgrades (target/setpoint editors like `src/ui/targetSheet.ts`, HUD trims/controls, pause/summary/share sheets, timers) MUST live in shared modules and apply cohesively across **all applicable modalities** (AirBike, Spin, Treadmill, Strength, Indoor/Outdoor Ruck) and zones (`Z2` & `Z5`) on every change—never forked or upgraded for a single modality alone.
- **Subsystem Context Router:** Read ONLY the matching truth card (`<= 40 lines`) before editing that area, and update it in place whenever a permanent decision, hardware target, or retired item changes. Treat `docs/ARMORY_FIT_TECHNICAL_REFERENCE.md` and `docs/ARMORY_MASTER_PRIMER.md` as archived deep lookups only (do not read upfront or maintain).
  - Clicker / ESP-NOW / Pod CAD & FW -> `docs/context/clicker.md`
  - Cameras / Auto-Clip / Compare / Highlights -> `docs/context/cameras_sharing.md`
  - AirBike / Spin / Treadmill / Polar / Docks -> `docs/context/cardio_hardware.md`
  - Strength UI / Wallboard / Room Voice / Remote -> `docs/context/strength_ui.md`
  - Health Sync / Watch Sleep / RHR / Daily Brief -> `C:\Users\davef\.gemini\config\skills\intervals-icu\SKILL.md`
  - Workouts / Mesocycles / `armory_cli.py` / APK Build -> `C:\Users\davef\.gemini\config\skills\armory-fit\SKILL.md`
- **Local Truth & Migrations:** Phone `IndexedDB` (`armory-fit` v2) + `localStorage` (`armory.settings.v1`, `armory.lifts.settings.v1`). Editing `src/lifts/seed.ts` requires a `localStorage`-guarded migration in `src/lifts/store.ts` (`LiftStore.load()`).
- **Cloud & Backup:** Intervals.icu (`i758105`) is post-workout logbook + MyWhoosh `fetchActivities` only (no planned-event staging; secrets out of git). Auto-backups write to phone `Documents/ArmoryFit Backup/` -> Drive `Backups/ArmoryFit Backup`.
- **Cardio & Effort:** 5 Hz BLE NUS (`6E400001-...`, passive FTMS); AirBike `ratio=11.1100`; FTP `182 W`, HRmax `186 bpm`, Z2 `128–130 W`, 4×4 `218–225 W`; RPE `3–10`.
- **Verify & Release:** `npx tsc --noEmit && npm test` -> `npm run build && npm test` -> `git commit` + `git push origin main` -> `.\scripts\android.ps1 -NoBump -Publish`.
- **Decision Catalog (anti-rework):** Before tuning/changing anything (encoders, cams, UI behavior, hosting, thresholds) run `python scripts/catalog.py search <keywords>`; after any permanent tweak, experiment, or rejected idea run `python scripts/catalog.py add ...` (one log: `docs/catalog/decisions.jsonl` -> generated `docs/DECISIONS.md`). Never create separate per-topic notes docs.
