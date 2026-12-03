# Armory Fit — Complete Technical & Programmer Reference (`v0.57+`)

Authoritative engineering specification for **Armory Fit** (`N:\Documents\Antigravity\Strength and Conditioning`, `com.froriep.armoryfit`), Dave Froriep's native Android Capacitor Strength & Conditioning application.

> Related docs:
> - Global Agent Skill: `C:\Users\davef\.gemini\config\skills\armory-fit\SKILL.md`
> - CLI Logbook Inspector: `C:\Users\davef\.gemini\config\skills\armory-fit\scripts\armory_cli.py`
> - Roadmap & Pending Hardware Upgrades: [TODO.md](./TODO.md)
> - A/V, Compute & Wall Display Setup: [ARMORY_AV_TECH_SETUP.md](./ARMORY_AV_TECH_SETUP.md)
> - ArmoryClicker Audio, Firmware & Benchmark Reference: [ARMORY_CLICKER_MASTER_REFERENCE.md](./ARMORY_CLICKER_MASTER_REFERENCE.md)
> - Gym Equipment & Exercise Inventory: [ARMORY_EQUIPMENT_SETUP.md](./ARMORY_EQUIPMENT_SETUP.md)
> - Hardware & Ecosystem Primer: [ARMORY_MASTER_PRIMER.md](./ARMORY_MASTER_PRIMER.md)
> - Lift Tracker Notes: [LIFT_TRACKER.md](./LIFT_TRACKER.md)

---

## 1. Architecture & Data-Flow Topology

```
┌────────────────────────────────────────────────────────────────────────────┐
│                        ANDROID PIXEL (com.froriep.armoryfit)               │
│  ┌──────────────────────┐    BLE GATT 5Hz NUS / HR     ┌────────────────┐ │
│  │ ESP32-C6 AssaultBike │─────────────────────────────▶│ @capacitor-    │ │
│  │ Polar H10 (0x180D)   │─────────────────────────────▶│ community/ble  │ │
│  └──────────────────────┘                              └───────┬────────┘ │
│                                                                ▼          │
│  ┌─────────────────────────────────────────────────────────────────────┐ │
│  │ WebView SPA (Vite + TypeScript)                                      │ │
│  │  • UI Screens (src/ui/*)   • LiftStore + ActiveLift (src/lifts/*)   │ │
│  │  • 1Hz Recorder (src/workout/recorder.ts)                            │ │
│  │  • Rolling Plan Queue + Projection (src/domain/plan.ts + calendar)   │ │
│  └────────────┬───────────────────────────────────────┬────────────────┘ │
│               │ Capacitor JS Bridge                   │ Local Storage    │
│               ▼                                       ▼                  │
│  ┌──────────────────────────────────┐   ┌──────────────────────────────┐ │
│  │ WorkoutForegroundService (Java)  │   │ IndexedDB `armory-fit` (v2)  │ │
│  │  • PARTIAL_WAKE_LOCK + Notif     │   │  workouts_meta               │ │
│  │  • WorkoutChime (MEDIA + duck)   │   │  workout_samples (1 Hz)      │ │
│  │  • RestOverlay (floating pill)   │   │  lift_sessions (w/ skipped)  │ │
│  │  • DCIM/Camera SAF video picker  │   │  lift_routines, lift_ex      │ │
│  │  • forceClose() hard exit        │   │  lift_videos (meta + blobs)  │ │
│  └──────────────────────────────────┘   │ + localStorage settings/queue│ │
│                                          └──────────────┬───────────────┘ │
└─────────────────────────────────────────────────────────┼──────────────────┘
                                                          │ REST API (Post-workout)
                                                          ▼
┌────────────────────────────────────────────────────────────────────────────┐
│                INTERVALS.ICU (`https://intervals.icu/api/v1`)              │
│  • POST /athlete/{id}/activities (TCX: Cardio OR HR-backed Strength)       │
│  • POST /athlete/{id}/activities/manual (No-strap Strength)                │
│  • PUT  /activity/{id} (Type, lifts/reps + `Skipped:` desc, RPE, kg_lifted)│
│  • GET  /athlete/{id}/activities (Read-only MyWhoosh sync into QueueState) │
│  • ZERO pre-workout planned event staging (removed in v0.33)               │
└───────────────────────────────────────┬────────────────────────────────────┘
                                        │ Queried via `armory_cli.py`
                                        ▼
                       PC Antigravity Sessions (Offline from Phone)
```

### Key Architectural Principles
1. **Android APK Primary (`davefroriep/armory`):** Deployed exclusively as a native Android APK built with Vite -> Capacitor `cap sync android` -> Gradle debug APK -> GitHub Releases (`armory-fit.apk`). Legacy PWA artifacts (`pages.yml`, `manifest.json`, `sw.js`) are removed (`v0.37`).
2. **100% Local Schedule & Workout Truth:** Planned workouts, projections, skipped states, carried-over extras, day templates, and workout histories are evaluated synchronously at `0 ms` latency from phone `localStorage` + `IndexedDB`.
3. **Intervals.icu = Post-Workout Logbook & Cross-App Activity Bridge:** Finished Strength & Cardio workouts upload automatically once finished (with retry queue for offline gym sessions). Pre-workout `createEvent`/`moveEvent` staging was retired in `v0.33`. Intervals.icu also acts as the readable cloud store so PC Antigravity threads (`armory_cli.py`) can inspect completed sets and skipped exercises without USB ADB.

---

## 2. Complete Repository Directory & Module Inventory

### Root & Build Pipeline
| File | Purpose |
| :--- | :--- |
| [package.json](../package.json) | Scripts: `dev`, `build` (`tsc --noEmit && bump-rev.mjs && vite build`), `build:ci`, `typecheck`, `test` (`vitest run`). |
| [rev.json](../rev.json) | Canonical `{ "major": 0, "build": N }` version counter read by `bump-rev.mjs` and `android.ps1`. |
| [scripts/bump-rev.mjs](../scripts/bump-rev.mjs) | Increments `rev.json`, regenerates `src/rev.ts` (`REV`, `REV_STAMP`), updates `android/app/build.gradle` `versionCode` & `versionName`. |
| [scripts/android.ps1](../scripts/android.ps1) | Sets `JAVA_HOME` (`C:\Users\davef\Tools\jdk-21`), `ANDROID_HOME` (`%LOCALAPPDATA%\Android\Sdk`), runs web build + `npx cap sync android` + `.\gradlew.bat assembleDebug` (external build dir `%LOCALAPPDATA%/armory-fit-build`), copies APK, optional `-Install` (`adb install -r`) and `-Publish` (`gh.exe release` upload as `armory-fit.apk`). |
| [scripts/make_setup_qr.py](../scripts/make_setup_qr.py) | Generates one-time QR codes (`armory://setup?key=...`) without committing keys into git. |

### Top-Level App Shell (`src/`)
| File | Key Exports & Responsibilities |
| :--- | :--- |
| [src/main.ts](../src/main.ts) | Hash router (`routes` map: `''`, `program`, `review`, `airbike`, `spin`, `treadmill`, `strength`, `settings`, `wallboard`), initializes `voice.init()`, `initWallboardSync()`, `initWidgetSync()`, `setLeaveGuard`, `allowNextRoute`, modal cleanup (`armory:dismiss`), `releaseBike()` on leaving `#/airbike`, native Android `appStateChange` (`kickSensors`, `calendar.checkDayRollover(true)`, `wallboard.refreshStatus()`, `pushWidgetCalendarNow()`) & hardware `backButton` stack. Launches background `retryPending()`. |
| [src/nav.ts](../src/nav.ts) | `parentHash(path)`: deterministic hierarchical Back tree (`#/strength/session` -> `#/strength`, `#/strength` -> `null` at `#/`). |
| [src/types.ts](../src/types.ts) | `Equipment` (`strength \| treadmill \| spin \| airbike`), `EQUIPMENT_LABEL`, `Sample` (`t, w, cad, hr, dist, kcal, tr`), `UploadState`, `WorkoutMeta`. |
| [src/emitter.ts](../src/emitter.ts) | Typed lightweight event pub/sub `Emitter<T>`. |
| [src/setup.ts](../src/setup.ts) | `initSetupLinks()`, `applySetup(key, aid)` handling `#setup=` fragments, `armory://setup?key=...`, and widget deep links (`armory://open?date=YYYY-MM-DD`, `armory://open?route=review`). |

### Persistence (`src/store/`)
| File | Key Exports & Responsibilities |
| :--- | :--- |
| [src/store/db.ts](../src/store/db.ts) | Opens IndexedDB `armory-fit` (version `2`). Object stores: `workouts_meta` (`id`), `workout_samples` (`[id, t]`), `lift_sessions` (`id`), `lift_routines` (`id`), `lift_ex` (`id`), `lift_videos` (`id`). Emits `metaSaved` on saved records. CRUD helpers incl. `putSamples()`. |
| [src/store/backup.ts](../src/store/backup.ts) & [src/ui/backupUi.ts](../src/ui/backupUi.ts) | Complete `armory-fit-backup` (`v: 2`, `schema: 3`) engine (Strength + `skipped`, Cardio metas + 1 Hz samples, routines, `QueueState`, full settings including `apiKey`, which is never baked into the APK). Atomically auto-writes `armory-fit-latest.json` (with 1 Hz samples) + slim daily `armory-fit-YYYY-MM-DD.json` (auto-pruned >14 days except `-01` monthly) to `Documents/ArmoryFit Backup/` for DriveSync -> Drive `Backups/ArmoryFit Backup` (`1Zdl0m9eAaZsPJRLI205Db4NT-Puui0iq`), plus 1-tap restore with `pre-restore-<ts>.json` safety snapshot (`v3`, `v2` & legacy `v1`). |
| [src/store/settings.ts](../src/store/settings.ts) | `Settings` interface & `DEFAULTS` (`voiceRoomEnabled: true`, `voiceEnabled: false`), persisted in `localStorage` key `armory.settings.v1` with one-time migration `armory.mig.room_voice_default.v1` and Node-safe `typeof localStorage !== 'undefined'` guard. Emits `settingsChanged`. |

### BLE, Sensors & Audio (`src/ble/`, `src/audio/`, `src/native/`)
| File | Key Exports & Responsibilities |
| :--- | :--- |
| [src/ble/transport.ts](../src/ble/transport.ts) | Unified transport selecting `CapacitorBleTransport` (`@capacitor-community/bluetooth-le`) natively vs Web Bluetooth in browsers. Persists MAC/device ids, handles `forgetAll()`. |
| [src/ble/link.ts](../src/ble/link.ts) | Reconnecting state machine `BleLink` (`idle \| scanning \| connecting \| connected \| lost \| unsupported`). Exponential reconnect backoff + freshness health checks. |
| [src/ble/devices.ts](../src/ble/devices.ts) | `hrLink` (`PolarLink`, service `0x180D`, char `0x2A37`, key `armory.ble.polar`), shared `NusBikeLink` for `bikeLink` (`AssaultBike`, key `armory.ble.airbike`) & `spinLink` (`SS2K_Tuner`, key `armory.ble.spin`, NUS `6e400001-...`, TX `6e400003-...`, RX `6e400002-...`, 6s silence timeout, `command()` helper). |
| [src/ble/parsers.ts](../src/ble/parsers.ts) | `parseHeartRate(DataView)`, `LineBuffer` newline frame assembler, `parseBikeLine(line)` supporting both `"dev":"airbike"` and `"dev":"spin"` (`w`, `cad`, `lvl`, `tlvl`, `tgt_w`, `mode`, `pot`, `pos`). |
| [src/ble/telemetry.ts](../src/ble/telemetry.ts) | Live `live` snapshot (`dev`, `hr`, `w`, `cad`, `fan`, `dist`, `kcal`, `spd`, `lvl`, `tgtW`, `mode`, `pot`, `pos`), virtual Spin odometer + `1 kJ = 1 kcal` integration when `dev === 'spin'`, rolling ring buffers for `hrAtTime(ms)` lookup (`1 Hz` backfill fidelity), freshness helpers, `hrBeat` & `bikeFrame` emitters. |
| [src/ble/sources.ts](../src/ble/sources.ts) | `ensureSensors({ bike })`, `activeBikeKind()`, `activeBikeLink()`, `kickSensors()`, `releaseBike()`, `chipView('hr' \| 'bike')`, `chipTap()`, `bikeStatusNote()`. Switches seamlessly between `AssaultBike`, `SS2K_Tuner` Spin, and `sim` (`src/ble/sim.ts`). |
| [src/audio/audio.ts](../src/audio/audio.ts) | Routes `setMetronome()` / `setVolume()` natively via `setNativeMetronome` (`WorkoutMetronome.java` `SoundPool` on Android APK, avoiding WebView `AudioContext` suspension and `AudioFocus` ducking), with WebAudio oscillator fallback + overshoot chirp, PCM WAV generator (`synthesizeBellPcm`, `encodeWav`, `ALERT_SPECS`, `ALERT_SAMPLE_RATE`), haptic `buzz()`. |
| [src/native/service.ts](../src/native/service.ts) | Capacitor `registerPlugin('WorkoutService')` wrapper: `workoutService` (`start`, `update`, `stop`, `setRest`, `clearRest`), `canShowRestOverlay`, `requestRestOverlayPermission`, `openAppInfoSettings`, `onNativeRestSync`, `setKeepScreenOn`, `setNativeMetronome`, `startNativeWallboard` / `stopNativeWallboard` / `getNativeWallboardStatus` / `pushNativeWallboardState`, `setNativeVoiceListening` / `getNativeVoiceStatus` / `onNativeVoiceResult`, `launchNativeVideoCamera`, `recordNativeVideo` (1-step `ACTION_VIDEO_CAPTURE`), `listNativeDeviceVideos` (`MediaStore` newest-first), `pickNativeDcimVideo`, `openNativeVideoUri`, `getPlayableNativeVideoUrl`, `exportNativeVideo`, `playNativeChime`, `saveBackupFile`, `pickBackupFile`, `checkNativeAppUpdate` / `downloadNativeAppUpdate` / `installNativeAppUpdate` / `openNativeInstallPermissionSettings`, `forceCloseApp`. |
| [src/native/appUpdater.ts](../src/native/appUpdater.ts) | Startup & foreground-resume APK self-updater (`appUpdater`): guards against active workouts, displays compact bottom download progress bar, handles one-time Android `Allow from this source` onboarding, and reacts to native `appUpdateProgress`/`appUpdateState` events. |

### Cardio & Scheduling Domain (`src/domain/`, `src/intervals/`, `src/workout/`)
| File | Key Exports & Responsibilities |
| :--- | :--- |
| [src/domain/airbikeCurve.ts](../src/domain/airbikeCurve.ts) | Official 18-anchor Assault AirBike Elite curve (`RPM_WATTS` `[15, 13]`..`[100, 1205]`), piecewise linear + cubic extrapolation `wattsForRpm()`, `rpmForWatts()`, `bpmForRpm(rpm) = rpm * 2`. |
| [src/domain/programs.ts](../src/domain/programs.ts) | `BASE_FTP = 182`, `PHASE_COLOR`, `PROGRAMS` (AirBike: `n4x4`, `v5x3`, `b6030`, `sprint1020`, `p6x2`, `tabata`, `z2`, `free`) & `SPIN_PROGRAMS` (`spin-z2`, `spin-z2-25`, `spin-z2-20`, `spin-n4x4`, `spin-v5x3`, `spin-b6030`, `spin-p6x2`, `spin-free` with direct `watts` targets), `programsForEquipment()`, `resolveProgram()`, `targetWatts()`. |
| [src/domain/timeline.ts](../src/domain/timeline.ts) & [engine.ts](../src/domain/engine.ts) | `WorkoutEngine`: `ready \| running \| paused \| finished`, accurate wall-clock elapsed calculation, `hydratePaused(elapsedSec)` crash-resume hydration, segment index locator, manual `skip()`, live segment extension when HR gate holds recovery open. |
| [src/domain/gate.ts](../src/domain/gate.ts) | `gateOpen()` & `recoveryLimitBpm()`: enforces floor (`minSec`), ceiling (`maxSec`), and HR threshold (`hr <= recoveryHrPct * hrMax`) in `gated` mode. |
| [src/domain/pacer.ts](../src/domain/pacer.ts) | `pacerDecision()` (metronome `transitions` 3 s ramp-up lead / 10 s intro tail / auto-mute vs `whole`; never plays rest tempo during work), `isRampUpTransition()`, `cueFor()` (AirBike RPM corridor `±1.5`), `wattsCueFor()` (Spin ERG corridor `±10 W`), `rampCueFor()`/`rampWattsCueFor()` (blocks slow-down cues during 5 s ramp-up), `computeGaugeModel()` (dual-target ramp bar), `hrCue()` (`HR_CEILING = 0.96`). |
| [src/domain/reps.ts](../src/domain/reps.ts), [profile.ts](../src/domain/profile.ts), [smooth.ts](../src/domain/smooth.ts), [rpe.ts](../src/domain/rpe.ts) | Per-rep avg W & HR drop tracker (`repStats`, `repNote`), SVG profile bar color/heights (`profileBar`), `WindowAvg` trailing time-window filter, 8-button `RPE_STEPS` (values `3..10`). |
| [src/domain/energy.ts](../src/domain/energy.ts) & [tcx.ts](../src/domain/tcx.ts) | `bodyProfile()`, `kcalFromSamples()` (Keytel et al. 2005 HR formula), `buildTcx()` (`Sport="Biking"` vs `"Other"` HR-only). |
| [src/domain/library.ts](../src/domain/library.ts) | `arrange`, `moveProgram`, `toggleHidden`, `restoreOrder` for user-reordered/hidden cardio programs. |
| [src/domain/plan.ts](../src/domain/plan.ts) | `PHASE1_PLAN` (24 steps, Weeks 1–4), `WEEK_THEMES`, `UPPER1_FINISH_ITEMS`, `ExtraWorkout`, `ScheduleEvent` (`scheduleLog`), `QueueState`, `appendScheduleEvents`, `reconcileQueue` (incl. passive overnight `missed_rollover` detection), `todayItemsFromQueue`, `projectPlan`, `buildWeekGlimpse`, `fmtWeekSpan`, `nextEquipmentSlot`, `nextTrainingDate`. |
| [src/domain/weeklyReview.ts](../src/domain/weeklyReview.ts) | `buildWeeklyReport`, `buildWeekPulse` (4-week rolling context), `analyzePatterns` (6-week 3-tier Signal-vs-Noise filter suppressing 1-off noise, watchlisting 2-wk signals, confirming at >=3 wks), `buildDebriefNarrative`, `shortSlotTitle`. |
| [src/native/widgetSync.ts](../src/native/widgetSync.ts) | `buildWidgetCalendarPayload` (7 Sun–Sat weeks `-2..+4`) & `initWidgetSync()` syncing local schedule + logged workouts to `ArmoryWeekWidgetProvider`. |
| [src/intervals/api.ts](../src/intervals/api.ts) | `call()`, `fetchAthleteProfile()`, `fetchLatestWellnessWeight()`, `syncAthleteFtp()` (also pulls smart-scale wellness weight + `weightDate`), `testConnection()`, `uploadActivity()`, `patchActivity()`, `createManualActivity()`, `fetchActivities()`, `fetchEvents()`, `deleteEvent()` (`intervals/parse.ts` removed `v0.37`). |
| [src/intervals/calendar.ts](../src/intervals/calendar.ts) | Singleton `calendar`: `msUntilNextLocalMidnight()`, `checkDayRollover()`, synchronous `syncLocalState()`, `markSlotDone`, `skipSlot`, `removeSlot`, `pushSlotToTomorrow`, `addSlotToTomorrow`, `pullTomorrowToToday`, `setStep`, `markSlotDoneEarly`, `makeupForSession`, `scheduleSkippedMakeup`. |
| [src/workout/recorder.ts](../src/workout/recorder.ts), [summary.ts](../src/workout/summary.ts), [share.ts](../src/workout/share.ts), [sync.ts](../src/workout/sync.ts) | `Recorder` (`1 Hz` sensor-driven writing directly to IndexedDB), `summarize()`, `buildCardioShareModel()` / `drawCardioShareCard()` / `renderCardioShareCard()` (`1080×1350` PNG shareable cards for Z5/Z2/HIIT/Free/Ruck), `syncWorkout()` (cardio/HR path delegates to `syncLiftWorkout` if strength lift exists), `retryPending()`, `pendingCount()`. |

### Lift Tracker Domain (`src/lifts/`)
| File | Key Exports & Responsibilities |
| :--- | :--- |
| [src/lifts/types.ts](../src/lifts/types.ts) | `MUSCLES` (17 codes), `Equip`, `ExType` (`weight \| bodyweight \| time`), `SetKind` (`n \| w \| d \| f`), `SetRxSpec`, `ExerciseRx`, `Exercise`, `ExRow`, `LiftSet`, `SessionEx`, `SkippedEx`, `LiftSession` (`camSessionId?`), `RoutineItem`, `Routine`, `VideoMeta` (`source`, `camera`, `lanUrl`, `clipStartMs`/`clipEndMs`, `trimStartSec`/`trimEndSec`), `uid()`. |
| [src/lifts/library.ts](../src/lifts/library.ts) | 125+ built-in exercises (`LIBRARY`, `LIBRARY_BY_ID`, `slug()`). Canonical pipe-delimited format `Name|equip|type|primary|secondary|aliases`. |
| [src/lifts/muscles.ts](../src/lifts/muscles.ts) | `GROUPS`, `MUSCLE_LABEL`, `EQUIP_LABEL`, `PRIMARY_WEIGHT = 1.0`, `SECONDARY_WEIGHT = 0.5`, `WEEKLY_BAND = [10, 20]`. |
| [src/lifts/seed.ts](../src/lifts/seed.ts) & [boostcampSeed.ts](../src/lifts/boostcampSeed.ts) | `PHASE1_ROUTINES` (`Lower 1`, `Upper 1`, `Lower 2`, `Upper 2` with universal `rx: ExerciseRx` targets), `SEED_EX_ROWS` (`triceps-isometric-hold` `45s` rest default), `matchRoutineByTitle()`, and `buildBoostcampSessions()` (`136` finished Boostcamp strength sessions / `1,854` sets for `PREVIOUS` & `1RM–40RM` rep records). |
| [src/lifts/settings.ts](../src/lifts/settings.ts) | `LiftSettings` in `localStorage` (`armory.lifts.settings.v1`): `unit`, `restSec` (`90`), `restAuto` (`false`), `restSound` (`true`), `showTimer` (`false`), `showAutoTimer` (`false`), `videoDelay` (`5`). `toDisplay`, `fromDisplay`, `fmtKg`, `stepsFor`. |
| [src/lifts/store.ts](../src/lifts/store.ts) | Singleton `lifts` (`LiftStore`): write-through RAM mirror over `lift_sessions`, `lift_routines`, `lift_ex`, `lift_videos`; `deletedSessionIds` discard tombstone + cold-boot unstarted preview cleanup; `SEED_KEY`, `CLEAN_TIMERS_KEY`, `STRIP_EX_NOTES_KEY`, `SEED_RX_KEY`, & `BOOSTCAMP_SEED_KEY` (`armory.lifts.boostcamp_seed.v1`) migrations; `bestE1rm()` for `%`-based prefill; `pagehide`/`visibilitychange` flush; `setMasterRestAuto`, `replaceEverywhere`, `exportAll`, `importAll`. |
| [src/lifts/active.ts](../src/lifts/active.ts) | Singleton `active` (`ActiveLift`): owns live `LiftSession`, attaches 1 Hz HR-only `Recorder` (skips attaching while paused), notifies `gymCam` on start/pause/resume/finish/discard, `ensureStarted` (`started = true`, auto-resumes if paused), `pause()`, `resume()`, `setElapsedSec()` (live duration edits + HR idle-gap compaction), `elapsedSec()`, `resetIfNoneLogged`, `startRest`/`adjustRest`/`clearRest` synced bi-directionally with native `WorkoutForegroundService`, `afterSetLogged`, `finish()` (hydrates `bwKg ??= settings.weightKg`, calls `pruneUnlogged(s)`, saves session + meta, triggers `syncWorkout`), `discard()`. |
| [src/lifts/logic.ts](../src/lifts/logic.ts) | Auto-fill (`buildExercise` with optional `ExerciseRx` / `% 1RM` prefill + `prevSetFor`), forward-fill (`editWeight`, `editReps`, `toggleDone`), `addSet`, `removeLastSet`, `deleteSet`, `swapExercise`, `supersetGroups`, `labels` (`1A/1B`), `effectiveRestAuto`, `collectUnfinishedItems`, `pruneUnlogged` (strips unlogged sets & `s.skipped`), `routineFromSession`, `hasSessionActivity`, `isSessionStarted`, `isSessionPaused`, `elapsedSessionSec`, `setSessionElapsedSec`, `estimateActiveSessionSec`, `pauseSessionClock`, `resumeSessionClock`, `driveUrlFor`. |
| [src/lifts/calc.ts](../src/lifts/calc.ts) | `MAX_RM = 12` (Epley `e1rm()` cap), `PR_MAX_REPS = 40` (`1RM–40RM` true Rep-Max PRs & `repBests`), `isWorking`, `totalLoadKg` (adds `bwKg` on `bodyweight`), `setVolumeKg`, Epley `e1rm`, `sessionStats`, `previousPerformance`, `repBests`, `computePRs`, `e1rmTrend`, `muscleSets`. |
| [src/lifts/summary.ts](../src/lifts/summary.ts) | `condenseSets`, `shortLine`, `setText`, `topSet`, `sessionPRs`, `intervalsDescription` (emits completed exercises + HR/kcal/RPE + notes without set-level skipped lines). |
| [src/lifts/intervals.ts](../src/lifts/intervals.ts) | `syncLiftWorkout` (serialized per session id via promise `chain`, uploads TCX if `hr.has` (`>=30` beats >= 30 bpm) else `createManualActivity`, then `patchActivity` with `WeightTraining`, `intervalsDescription`, `icu_rpe`, `kg_lifted`, `moving_time`, `elapsed_time`), `resyncSession`, `updateFinishedDuration`. |
| [src/lifts/mp4.ts](../src/lifts/mp4.ts) & [share.ts](../src/lifts/share.ts) | MP4 `mvhd` box creation timestamp parser + `PXL_YYYYMMDD_HHMMSS` Drive query builder; `1080×1350` PNG share-card renderer + Capacitor `Share`/`Filesystem` saver. |
| [src/lifts/trimmer.ts](../src/lifts/trimmer.ts) | Pure `1 ms`-accurate trim state machine (`FRAME_FPS = 30`, `MIN_TRIM_SPAN_SEC = 0.25`, `dragTrimHandle`, `stepTrimFrames` `±5f/±1f`, `jogTrimDelta`, `resolvePlayStart`, `fmtPreciseTime`) coupling the active Left/Right bar and playhead without `0.1s` rounding drift. |
| [src/lifts/gymCam.ts](../src/lifts/gymCam.ts) & [tape.ts](../src/lifts/tape.ts) | OptiPlex (`192.168.1.152:8766`) `armory-cam` LAN DVR client (`gymCam`): `/api/ping` probe + `clockOffsetMs`, session lifecycle hooks, camera-selected `armSet`/`stopAndSaveArmed` (`< 3s` arm auto-skip via `/api/clip/cancel`, `45s` cut timeout + retry + auto-stop on manual `✓` or voice log), `autoClipPr`, Smart Set Discovery (`detectSmartSets` -> `/api/sets/detect`, `computeSetSearchContext`, `pickCandidateForSet` with `<= 20s` batch grouping & 1-to-1 chronological batch matching), `tapeStreamUrl`/`stopTapeStream`, permanent MP4 trimming (`trimClip`/`trimSetClips` -> `/api/clip/trim`), `getTapeTimeline` + `fetchTapePack`, and synchronized `extendTapeClip`/`extendSetClips` (`±5s` 2-week tape pulls across saved angles). |
| [src/lifts/prescriptions.ts](../src/lifts/prescriptions.ts) | `resolvePrescription()` & `prescriptionFor()` supporting RPE/rep-range, `% 1RM / TM` (`5 lb` / `2.5 kg` rounding), and fixed/ramp `setsRx` modes (`roadmapLine` + `prescribedSets`, zero RIR/cues) across Day Zoom, Phone cards, and Wallboard. |
| [src/lifts/cursor.ts](../src/lifts/cursor.ts), [voiceParser.ts](../src/lifts/voiceParser.ts) & [voice.ts](../src/lifts/voice.ts) | Superset-interleaved execution sequence (`1A Set 1 -> 1B Set 1 -> 1A Set 2 -> 1B Set 2`), `resolveTargetSet`, `advanceCursorAfterLog`, `stepExerciseCursor`, `jumpToExerciseCursor` (`"2B"` / `"two b"` / name match), spoken number/dumbbell plural/`same` + `cam_arm`/`cam_clip_last` camera voice parsing (`voiceParser.ts`, plus `SET_CONFIRM_TAGS` / `pickSetConfirmTag` non-repeating set confirmations, `voiceIntentKey`, `voiceTokenMatchPct`, `AB_SHOOTOUT_PHRASES`), and foreground-scoped `voice` controller (`VoiceController`) supporting both the default OptiPlex **PowerConf S330 Room Mic SSE relay** (`:8766/api/voice/events`, `/api/voice/context`, `/api/voice/ack` neural TTS speaker readback), passive Dual-Mic A/B benchmarking (`voiceAbCompare`, 4.5s cross-source dedup -> `/api/voice/ab/sample`), Guided 10-Phrase Shootout (`voiceAbSheet.ts`), and optional Pixel on-device speech recognition with 6.5s wake window, undo stack, `camHandler`, and hold-countdown trigger. |

### Gym Display Wallboard (`src/wallboard/`)
- **Per-set Gym Cam tiles (0.9x+):** each Lift set row on the wallboard gets one tile (primary camera only): **red** = recording (live station-cropped MJPEG /api/stream?cropped=1), **yellow** = saving (live), **blue** = committed clip (looped, trimmed). Built in uildWallboardState -> clipOf; rendered by a persistent fixed overlay layer (syncClips) so re-renders never reload streams.
- **Clip save pipeline (/api/clip):** cut_clip encodes with linear defish and returns immediately (yellow -> blue ~15-20 s); LED deflicker (~44 s per 84 s clip) and the Google Drive mirror run in a background thread (_postprocess_clip_bg). End workout awaits gymCam.waitUntilSaved(120 s); replay commands wait up to 240 s for a saving clip; **Lift settings -> Auto playback** casts each newly blue clip to the TV.
- **Voice:** cancel/stop/close/end/exit/hide/dismiss/kill x playback/replay/video/clip/tv close the TV replay. Clicker wakes chime once (server dedupe + ack guard).
| File | Key Exports & Responsibilities |
| :--- | :--- |
| [src/wallboard/snapshot.ts](../src/wallboard/snapshot.ts) & [state.ts](../src/wallboard/state.ts) | Pure `buildWallboardSnapshot()`, `isWallboardWorkoutActive()` (`lift.started && !paused` or `!cardio.paused`), & singleton wrapper `buildWallboardState()` assembling `lift` (`WallboardLiftStage` `single` + `onDeck` vs shared `superset` pair, active-only dashed input slots + deeply ghosted queued sets, punctuated `"Armory, Done!"` delta `voiceHint` chips, 2-line Right-Column `exercises` roadmap with `resolvePrescription()` / `condenseSets()`, rest/hold bars, HR readiness), `cardio`, and `standby` payloads. |
| [src/wallboard/page.ts](../src/wallboard/page.ts) & [sync.ts](../src/wallboard/sync.ts) | Self-contained 10-foot dark Live-Set Cockpit `WALLBOARD_HTML` SPA (dual-mount `/state` & `/events` vs `/wallboard/*` for OptiPlex relay, `1.28fr 1fr` grid, `.wb-chk` checkboxes, 2-line `.ex-main` roadmap inside `.ex-ss` brackets, `> 12 s` `PHONE PAUSED` stale-stream watchdog, SSE + WakeLock) and `wallboard` controller streaming through non-blocking SSE coalescing + LAN-origin-gated POSTs (`WallboardServer.java`) and (`wallboardRelayEnabled` default `true`, `v0.61+`) OptiPlex `:8766/api/wallboard/*` to ADB-wake & launch Silk on the 32" Fire TV on workout start and sleep 30s after finish. |

### UI Layer (`src/ui/`, `src/ui/lifts/`, `android/`)
- **Core UI:** [home.ts](../src/ui/home.ts), [dayZoom.ts](../src/ui/dayZoom.ts), [chrome.ts](../src/ui/chrome.ts), [program.ts](../src/ui/program.ts), [equipment.ts](../src/ui/equipment.ts), [cardioWorkout.ts](../src/ui/cardioWorkout.ts), [hud.ts](../src/ui/hud.ts), [summaryView.ts](../src/ui/summaryView.ts), [bikeSheet.ts](../src/ui/bikeSheet.ts), [hrSheet.ts](../src/ui/hrSheet.ts), [hr.ts](../src/ui/hr.ts), [settings.ts](../src/ui/settings.ts), [wallboardPreview.ts](../src/ui/wallboardPreview.ts), [strength.ts](../src/ui/strength.ts), [dom.ts](../src/ui/dom.ts), [leaveGuard.ts](../src/ui/leaveGuard.ts), [style.css](../src/style.css).
- **Strength UI:** [index.ts](../src/ui/lifts/index.ts), [train.ts](../src/ui/lifts/train.ts), [session.ts](../src/ui/lifts/session.ts), [timeSheet.ts](../src/ui/lifts/timeSheet.ts), [summary.ts](../src/ui/lifts/summary.ts), [history.ts](../src/ui/lifts/history.ts), [progress.ts](../src/ui/lifts/progress.ts), [exercises.ts](../src/ui/lifts/exercises.ts), [exercise.ts](../src/ui/lifts/exercise.ts), [routine.ts](../src/ui/lifts/routine.ts), [settings.ts](../src/ui/lifts/settings.ts), [picker.ts](../src/ui/lifts/picker.ts), [video.ts](../src/ui/lifts/video.ts), [cards.ts](../src/ui/lifts/cards.ts), [charts.ts](../src/ui/lifts/charts.ts), [kit.ts](../src/ui/lifts/kit.ts), [lifts.css](../src/ui/lifts/lifts.css).
- **Android Java:** [MainActivity.java](../android/app/src/main/java/com/froriep/armoryfit/MainActivity.java), [WorkoutServicePlugin.java](../android/app/src/main/java/com/froriep/armoryfit/WorkoutServicePlugin.java), [WorkoutForegroundService.java](../android/app/src/main/java/com/froriep/armoryfit/WorkoutForegroundService.java), [WorkoutNotif.java](../android/app/src/main/java/com/froriep/armoryfit/WorkoutNotif.java), [WorkoutChime.java](../android/app/src/main/java/com/froriep/armoryfit/WorkoutChime.java), [WorkoutMetronome.java](../android/app/src/main/java/com/froriep/armoryfit/WorkoutMetronome.java), [WallboardServer.java](../android/app/src/main/java/com/froriep/armoryfit/WallboardServer.java), [VoiceRecognitionManager.java](../android/app/src/main/java/com/froriep/armoryfit/VoiceRecognitionManager.java), [RestOverlay.java](../android/app/src/main/java/com/froriep/armoryfit/RestOverlay.java), [LocalMediaServer.java](../android/app/src/main/java/com/froriep/armoryfit/LocalMediaServer.java), [Mp4Trimmer.java](../android/app/src/main/java/com/froriep/armoryfit/Mp4Trimmer.java).

---

## 3. Storage Schemas, Keys & Mandatory Migration Pattern

### IndexedDB `armory-fit` (Version `2`)
| Store Name | Key Path | Record Shape & Retention Notes |
| :--- | :--- | :--- |
| `workouts_meta` | `id` | `WorkoutMeta`: `status` (`active\|finished\|saved\|discarded`), `upload` (`none\|pending\|done`), `patched`, `activityId`, `planSlot`, `rpe` (`3..10`), `notes` (`repNote` for AirBike). Written on start & every state transition. |
| `workout_samples` | `[id, t]` | `{ id: string, t: number, w, cad, hr, dist, kcal, tr }`: written 1x/second during live cardio or HR-paired Strength sessions. Enables crash recovery (`activeIncomplete` banner on `#/`). |
| `lift_sessions` | `id` | `LiftSession`: `{ id, name, routineId, eventId, planSlot, startMs, endMs, pausedAt?, pausedMs?, status: 'active'\|'done', started, manualStart, exs, skipped?: SkippedEx[], note, rpe, bwKg, camSessionId? }`. Only one `status === 'active'` should exist at a time. |
| `lift_routines` | `id` | `Routine`: `{ id, name, items: [{ exId, sets, ss?, rx? }], createdMs, order }`. Seeded once from `PHASE1_ROUTINES`. |
| `lift_ex` | `id` | `ExRow`: overrides (`note`, `restSec`, `restAuto`, mandatory `cams?: string[]` with `'Rack Cam'` fallback, or custom `Exercise` fields + `archived`). |
| `lift_videos` | `id` | `VideoMeta` (`id`) + optional `BlobRow` (`id: "blob:<videoId>"`). Native APK stores `linkOnly: true`, `uri` (`content://` persisted), `lanUrl` (`http://...` Gym Cam), `source`, `camera`, `fileName` (`PXL_...`), `bytes`, `fileMs`, `durationSec`, `clipStartMs`/`clipEndMs`, non-destructive `trimStartSec`/`trimEndSec`, and `200px`-wide JPEG `thumb`. |

### `localStorage` Keys
| Key | Owner | Schema / Role |
| :--- | :--- | :--- |
| `armory.settings.v1` | `src/store/settings.ts` | Global `Settings` (`athleteId`, `apiKey`, `ftp`, `hrMax`, `sex`, `weightKg`, `weightDate`, `birthDate`, `recoveryMode` [default `'timed'`], `recoveryHrPct`, `programOrder`, `programHidden`, `programTargets`, `metro*`, `chime`, `haptics`, `needleSmooth`, `simulator`, `restDay`, `wallboardEnabled`, `wallboardPort`, `wallboardRelayEnabled`, `voiceEnabled`, `voiceRoomEnabled`, `voiceWakeWord`, `voiceReadback`, `gymCamEnabled`, `gymCamUrl`, `gymCamAutoPr`, `gymCamBuddyMode`, `queue: QueueState`). |
| `armory.lifts.settings.v1` | `src/lifts/settings.ts` | `LiftSettings` (`unit`, `restSec`, `restAuto`, `restSound`, `showTimer`, `showAutoTimer`, `videoDelay`). |
| `armory.ble.polar` / `armory.ble.airbike` / `armory.ble.spin` | `src/ble/devices.ts` | Saved native BLE device IDs (`deviceId`, `name`) for Polar H10, AssaultBike, and SS2K_Tuner zero-chooser auto-reconnect. |
| One-time migration keys | `store.ts` / `calendar.ts` / `settings.ts` | `armory.lifts.seeded.v1`, `armory.lifts.clean_timers_rows.v1`, `armory.lifts.clean_timers_cfg.v1`, `armory.lifts.strip_ex_notes.v1`, `armory.lifts.seed_rx_phase1.v1`, `armory.lifts.boostcamp_seed.v1`, `armory.cleanup_staged_events.v1`, `armory.backfill_skipped_z5.v1`, `armory.extra_u1_finish_2026_11_16.v1`, `armory.mig.room_voice_default.v1`, `armory.mig.timed_recovery_default.v1`. |

### Critical Invariant: Seeding vs. Existing Device Upgrades
Because `PHASE1_ROUTINES` and `SEED_EX_ROWS` only run when `armory.lifts.seeded.v1` is absent (`LiftStore.load()`), **editing `seed.ts` alone does NOT update templates on Dave's existing phone**. Any developer or agent modifying an existing routine or exercise note **must** add an idempotent, `localStorage`-guarded migration in `LiftStore.load()` (`lift_routines`/`lift_ex`) or `Calendar` constructor (`QueueState`/`extras`). Guard every `localStorage` read/write with `typeof localStorage !== 'undefined'` for Node `vitest`.

---

## 4. Routing, Navigation Tree, Leave Guards & Native Exit

- **Hash Router (`src/main.ts`):** Splits `#/<path>?<query>` into `[section, ...args]` + `URLSearchParams`.
- **Parent Back Hierarchy (`src/nav.ts` `parentHash`):**
  - `#/` -> `null` (triggers `promptExit()` `"Exit Armory Fit? -> Yes"` -> `forceCloseApp()` which calls Android `WorkoutServicePlugin.forceClose()`: stops foreground service, iterates `ActivityManager.getAppTasks()` calling `setExcludeFromRecents(true)` + `finishAndRemoveTask()` to clear the Android Recents card cleanly).
  - `#/program`, `#/airbike`, `#/spin`, `#/treadmill`, `#/settings`, `#/strength`, `#/strength/history`, `#/strength/progress`, `#/strength/exercises` -> `#/`
  - `#/wallboard` -> `#/settings`
  - `#/airbike/p/<id>`, `#/spin/p/<id>` -> `#/` (live HUD returns directly to Home); `#/airbike/w/<id>`, `#/spin/w/<id>` -> `#/<eq>`
  - `#/strength/summary/<id>`, `#/strength/workout/<id>` -> `#/strength/history`
  - `#/strength/session/<id>` -> `#/strength/workout/<id>` (historical session editor returns to its workout detail)
  - `#/strength/exercise/<id>` -> `#/strength/exercises`
  - `#/strength/session`, `#/strength/hr` -> `#/` (live workout/preview & Ruck/HR return directly to Home)
  - `#/strength/routine/<id>`, `#/strength/settings` -> `#/strength`
- **Hardware Back Interception Priority (`MainActivity`/`App.addListener('backButton')`):**
  1. Topmost visible `.lmodal` / `.modal` (dispatches `armory:dismiss` to close cleanly).
  2. `#dayZoom` `[data-back-today]` when Home is zoomed to a non-today date -> jumps back to Today.
  3. `parentHash(routeKey)` -> walks cleanly up the hierarchy.
  4. Root `#/` -> `promptExit()`.
- **Leave Guard & Crash Resume:** Active Cardio (`#/airbike/p/<id>`) and `Ruck / Outdoor HR` (`#/strength/hr`) use `LeaveGuard`, which also intercepts Capacitor Android hardware Back via `nav.ts` and persists active Ruck/Cardio crash-resume snapshots cleanly (Cardio restores `releasedGates` via `WorkoutEngine.hydratePaused`; Ruck resumes paused from Home). Active lifting (`#/strength/session`) intentionally has **no** leave-confirmation trap — tapping `< Back` returns directly to Home (`#/`) while the sticky `Resume ›` banner stays pinned below every screen header.

---

## 5. Complete Screen-by-Screen, Button & Gesture Reference

### 5.1 `#/` — Home Shell (`src/ui/home.ts`, `src/ui/chrome.ts`, `src/ui/dayZoom.ts`)
- **Fixed `100dvh` App Shell (`.screen.home-app`):** Non-scrolling outer shell with four structural tiers:
  1. **Pinned Top Bar + Live Resume Strip + Locked Week Calendar (`#calDock`):**
     - `topbar`: `ARMORYFIT` wordmark, `[ ♥ HR ]` telemetry chip (opens `#hrBody` modal anywhere), `[ ⚙ ]` (`#/settings`). Note: tapping the `BIKE` chip (`[ RPM ]` / `[ CONNECT BIKE ]`) anywhere opens `openBikeSheet()` diagnostics/controls when connected or pairs when disconnected.
     - `#calDock`: Week span (`NOV 15 – 21`), conditional `Today ↩` pill when viewing another date, `‹` / `›` week shift buttons (`±7d`), 7 Sunday–Saturday columns (`wk-d`, `78px`) with equipment icons (`up to 2`) or `REST` label, green `✓` badge if done. **Horizontal touch swipe** across `#calDock` shifts weeks (`±7d`) with directional slide animation.
  2. **Locked `TODAY` Hero Dock (`.home-today-dock` -> `.prog-hero`):**
     - Clickable `[data-snap-today]` `TODAY · WK X · Step/24` pill header (snaps calendar week strip and `#dayZoom` back to Today), `Full Program ›` link (`#/program?w=X`), streamlined 1-line completed rows (`✓ Done` scrolls/focuses Today), 1-line pending/carried rows (`Title`, `Start` link deep-linking to `#/strength?pick=...&start=1` or `#/airbike/p/<id>?pick=...`, + `⋯` slot menu with `Mark done`, `Skip`, `Push to tomorrow`, `Add to tomorrow`, `Remove workout`), plus `Pull to Today` when Today is clear and the next step sits on a future date.
  3. **Scrollable Middle Body (`.home-scroll`):**
     - Conditional crash recovery card (`Unfinished workout` -> `Resume` [`#/airbike/p/<id>?resume=<id>`] / `Save & upload` / `Discard`) & offline sync card (`N workouts waiting to upload` -> `Retry now`).
     - **Always-Open Inline Day Zoom (`#dayZoom`, `flex-shrink: 0`):** Scrollable vertically without clipping even on 2-workout days; displays `selectedYmd` (defaults to Today; auto-advances at local midnight via `msUntilNextLocalMidnight()` and on foreground resume). Supports **horizontal touch swipe** (`±1d`) and `‹` / `›` header arrows, status pill (`● Today`, `✓ Today · Done`, `Tomorrow`, `✓ Done`, `Skipped`, `Past`, `Projected`), `Wk X · Day Y`, completed lift cards (exercise list, sets condensed, PR stars, `Full workout & edit ›`; zero exercise sticky notes displayed), completed cardio cards (`hms`, avg/max W, avg/max HR, kJ, RPE, rep notes, plus `Details & delete ›` link to `#/airbike/w/<id>`), skipped slots with amber `(skipped)` pill (removed slots omitted cleanly), carry-over `ExtraWorkout` cards, planned future strength slots resolved via `matchRoutineByTitle` + `resolvePrescription()` with clickable `Edit template ›` and `Last:` sets, compact per-workout **`Do this workout now`** buttons inside each pending `.sh-slot` card (`launchDayZoomSlot`), plus a side-by-side `.dz-acts` row with conditional `Shift schedule to here` (only on future/past steps) and `View Full Program` (`#/program?w=X`).
  4. **Pinned Bottom Icon-Only Machine Dock (`.home-dock`):** Icon-only buttons (`aria-label`) for `Strength` (`#/strength`), `Treadmill` (`#/treadmill`), `Spin` (`#/spin`), `AirBike` (`#/airbike`), with glowing blue `.has-today` dot when scheduled today.

### 5.2 `#/program` — Full 4-Week Block (`src/ui/program.ts`)
- Progress card: `N / 24 sessions`, `%` progress bar, `Target Jan 8 10K`, clickable `Rest: Sun ▾` picker (`Sunday..Saturday` or `No fixed rest day`).
- `Wk 1`–`Wk 4` tabs (`●` on current week, `✓` when week resolved), projected date span next to week title (`Week 2 (Tomorrow – Fri, Nov 27)`), theme string (`WEEK_THEMES`).
- Step cards (`.p-step`): color-coded left border (`blue` current, `green` done/early, `slate` skipped/upcoming), slot rows showing `(skipped)` strikethrough amber or `✓` or duration.
- **Tap any step card -> `openStepSheet(stepIndex)`:** Shows completed session details, planned exercises (with `Last:` sets), or cardio description, plus contextual actions (`Start <Name>`, `Do <Name> Today`, `Mark <Name> Done Today`, `Shift schedule to here`, `Close`).

### 5.3 `#/airbike`, `#/airbike/p/<id>` & `#/airbike/w/<id>` — AirBike Selector, HUD & Ride Detail (`src/ui/equipment.ts`, `src/ui/hud.ts`, `src/ui/cardioWorkout.ts`, `src/ui/bikeSheet.ts`)
- **Selector (`#/airbike`):** Equipment `Today` program card, `Guest` toggle (switches AirBike/Spin into `GUEST MODE · NO UPLOAD` with a pre-start target confirmation modal pre-populated at Dave's stored target, fixed timers, and zero IndexedDB/Intervals/schedule writes), `Reorder` toggle (edit mode with `★` pin to top, `↑`, `↓`, `Hide` -> collapsible `HIDDEN` drawer with `Show`), visible program cards with direct whole-RPM targets (`4×4 = 54 RPM`, `5×3 = 55 RPM`, `60/30 = 56 RPM`, `Z2/Free = 45 RPM`) and curve watts, `Last: X W` chips from the latest completed session per program, total Z5 work duration, conditional `HR-gated rest` chip (when `recoveryMode === 'gated'`), and `TODAY` highlight, `RECENT RIDES` list linking to `#/airbike/w/<id>`, plus bottom `Free Ride` banner (`#/airbike/p/free`).
- **Tactical HUD (`#/airbike/p/<id>`):**
  - Header with `< Back` (pauses instead of dropping if running), `[ ♥ BLE ]` bike chip (displays live RPM/connection state; tap opens `openBikeSheet()` diagnostics modal showing Power, Pedal RPM, Fan RPM, Pulses, `DT (µs)`, `RATIO`, odometer, `Zero Bike Distance & Calories` [`RESET_PULSES`], and `Disconnect Bike`), `[ ♥ HR ]` chip.
  - Supports `?resume=<id>` crash-recovery hydration via `WorkoutEngine.hydratePaused(elapsedSec)` straight into `#pauseModal` and engages native `setKeepScreenOn(true)` (`FLAG_KEEP_SCREEN_ON`) while running.
  - **Overview & Profile Bar (`#tl`):** Proportional segment bars (height/color = `% FTP`), dashed `100% FTP` horizontal line, live `#tlHead` playhead (or `.tl-fill` on goal/free rides).
  - **Phase Banner + Live Target Trim (`±1 RPM` AirBike / `±5 W` Spin):** Phase badge (`READY`, `WARM-UP`, `WORK`, `FLOAT`, `EASY SPIN`, `COOL-DOWN`, `COMPLETE`), `REP i/n`, target cadence & Watts; Zone 2/Zone 5 cards expose `−1 RPM` / centered reset label / `+1 RPM` live adjustments (whole RPMs only on AirBike; `±5 W` on Spin ERG).
  - **Big Countdown & Next Cue (`#cd` / `#next`):** Shows exact protocol countdown (`mm:ss`) in default `timed` mode (or HR-gate status `+mm:ss` when `gated` extends past `minSec`), plus `NEXT:` preview. Only real transition countdowns (`<= 5 s`) turn red (`.hot`).
  - **Goal Stepper (`#goalCtl`, pre-start on `time`/`cal`):** `−` / `+` minutes or Assault kcal.
  - **5 Hz Sweet-Spot Horizon Gauge (`#gauge`):** Colored target corridor (`±1.5 RPM`), live smoothed needle (`0/1/2/3 s` selectable in Settings), dynamic status cue (`ON TARGET`, `PICK IT UP`, `+X W TOO HOT — EASE OFF`, HR-ceiling warning, or HR-recovery target prompt). Triggers native `WorkoutMetronome` (`2×RPM`) and launch-overshoot chirp (first 15 s of work block at `>+3.0 RPM`).
  - **3 Metric Cards + 5-Cell Strip:** Large `HEART RATE`, `POWER`, `CADENCE`, plus `ELAPSED`, `LEFT/AVG W` (`MAX W` on Free Ride / Goal rides), `AVG W`, `KCAL` (Assault kcal), and `Z5 BANK` (cumulative seconds `>= 90% HRmax` on Z5 programs, matching Intervals.icu Z5) or `DIST MI`.
  - **Controls:** `METRONOME` toggle, conditional `SKIP` button (advances to next segment), `START` / `PAUSE`.
  - **Modals & Summary:** Pause sheet (`Resume`, `Finish workout`, `Discard workout` -> returns to `#/`), Auto-completion sheet (`Finish & rate`, `Keep riding`), followed by `renderSummary()` (`summaryView.ts`): live `1080×1350` `CardioShareModel` PNG card preview (`cardioShare.ts` + `workout/share.ts`) showing phase-colored power bars, smooth HR overlay, working/resting avg wattage, Z5/Z4+Z5 bank or Z2 aerobic drift/EF, per-rep/set splits, and `Z1–Z5` HR zone distribution bar (live-updating on RPE tap), collapsible `Detailed stats & splits`, mandatory 8-word RPE (`3..10`), automatic next-target progression toggle (`evaluateCardioProgression`), `Share workout card` in all pre/post-save & Guest states, `Save & upload to Intervals.icu`, `Discard workout` (returns to `#/`). Guest Mode summary omits RPE/save/upload and returns cleanly to `#/<eq>`.
- **Saved Cardio / Outdoor HR Detail (`#/airbike/w/<id>` / `#/spin/w/<id>` via `cardioWorkout.ts`):** Live `1080×1350` shareable card preview + topbar/footer `Share workout card` button (`openCardioShareCard`), collapsible `Detailed stats & splits` (Time/Power/Cadence/Work/HR/Distance stat grid, `SPLITS & RECOVERY` notes, `HEART RATE ZONES`), Intervals.icu sync status + `Open ↗` / `Retry upload`, 8-word RPE editor (`3..10`) updating card & triggering re-sync, and `Delete workout` (`confirmSheet` + `discard`).

### 5.4 `#/spin` & `#/treadmill` (`src/ui/equipment.ts`)
- Displays equipment-scoped `TODAY` / `Next` program preview card (with `Preview` step modal button) and hardware calibration readiness note (`SS2K` power-pedal calibration / `Horizon T101 Pod`).

### 5.5 `#/strength` — Strength Train Hub (`src/ui/lifts/train.ts`)
- Topbar `< Back` (`#/`), `[ ♥ HR ]`, `[ ⚙ ]` (`#/strength/settings`). Auto-starts `?pick=<planSlot>&start=1` if launched from Home or auto-focuses `[data-plan-card]` when `?pick=` is passed.
- **Cards:** `STRENGTH · PROGRAM` (today's Strength & Carry-over rows with `Start` + `⋯`), prominent `Custom Workout` freestyle banner (`Open ›` or `Start ›`, with conflict dialog if another routine is active), collapsible `DAY TEMPLATES · N` drawer (`+ New day` -> `#/strength/routine/new`, routine cards with `⋯` [`Edit day`, `Duplicate`, `Move up`, `Move down`, `Delete day`] and `Start`), plus `Ruck / Outdoor HR` link (`#/strength/hr`).
- **4-Tab Bottom Navigation (`kit.ts`):** `Train` (`#/strength`), `History` (`#/strength/history`), `Progress` (`#/strength/progress`), `Exercises` (`#/strength/exercises`). Every Strength screen except active `#/strength/session` and `#/strength/summary/<id>` mounts the sticky top `Resume ›` bar whenever `isSessionStarted(lifts.active)`.

### 5.6 `#/strength/session` & `#/strength/session/<id>` — Active Lift & Edit Mode (`src/ui/lifts/session.ts`)
- **Zero-Trap Back, Deferred Clock & Pause/Resume (`v0.37+`):** Back `<` navigates cleanly to `#/strength` (or `#/strength/workout/<id>` in edit mode) without nagging modals. Active clock rests at `0:00` preview mode with a visible **`▶ Start`** pill button until Set 1 is checked (`✓`), a video is linked, or `▶ Start` is tapped manually. Once started, header displays **`⏸ Pause`** / **`▶ Resume`** (`active.pause()` / `active.resume()`): pausing stops active timer accumulation (`pausedAt`/`pausedMs`), halts idle HR sample recording during multi-hour breaks, and turns `mountTopResume` dot amber with `· paused`. Any subsequent check (`ensureStarted`) auto-resumes. Checking then unchecking Set 1 resets clock & pause tracking if `manualStart` is false (`resetSessionClock`).
- **Header & Keep-Awake (`v0.40+`):** Tap workout title to rename (`promptSheet`), tap the elapsed clock pill (`.sclock-btn`) to open **Edit Workout Time** (`openEditTimeSheet` with `HR:MIN:SEC` editor, `−1h/−15m/−5m/+5m/+15m` adjusters, preset chips, and 1-tap `Trim idle time` estimation from logged set timestamps), `[ ▶ Start | ⏸ Pause | ▶ Resume ]`, rolling `[ Since last m:ss ]` pill (`secondsSinceLastSet` resetting on every set check; also shown on Wallboard `.brand`), `[ ● CAM | ● REC | ● GUEST REC | 👥 CAM ]` pill (`#scampill`, opens **Gym Camera & Buddy Mode** sheet with `Lifting With a Buddy` toggle persisted via `Settings.gymCamBuddyMode` and synced with `#/settings` + voice `"buddy mode on/off"` / `"solo mode"`, Guest Clip capture/library across explicit station cameras, and live framing), `[ 🎤 ROOM | MIC | ARMED | MIC … ]` live mic pill (opens **Voice Input** sheet toggling OptiPlex `PowerConf S330 Room Mic` ON by default, Pixel `Phone Mic` OFF by default, and `Spoken Readback`), `[ ♥ HR ]`, `[ ⋯ ]` Workout Options (`Rename workout`, `Edit workout time`, `Add/Edit workout note`, `TV Wallboard`, `Discard/Delete workout`). Active live sessions engage `setKeepScreenOn(true)` (`FLAG_KEEP_SCREEN_ON`) for the full duration of `#/strength/session`.
- **Superset Brackets (`supersetGroups`):** Adjacent exercises with `ss: true` wrap in alternating blue/emerald `.ss-group` containers tagged `SUPERSET`, labelled `1A`, `1B`, `2A`, `2B` (`labels()`).
- **Exercise Card (`.xcard`):**
  - Subtitle shows week-scaled target (`repTarget · rpeTarget`). Tap Exercise Name or `⋯` -> **Exercise Action Sheet:**
    - `Swap exercise` -> picks replacement from `picker.ts` (lists `SIMILAR` primary movers first) -> **3-Scope Prompt:** `Just today`, `This day · <Routine>` (patches `lift_routines`), or `Everywhere` (`replaceEverywhere`).
    - `Superset with next` / `Remove superset with next`.
    - `Settings` -> **Per-Exercise Timer & Card Settings Sheet:** `Show timer` (`showTimer`), `Show auto-timer` (`showAutoTimer`), `REST DURATION THIS EXERCISE` chips (`0:30..5:00`), `ASSIGNED CAMERAS` (`ExRow.cams`, mandatory `>= 1` station camera across `Rack Cam`, `Smith Cam`, `Smith Wide`, `Fly Machine Cam`, `Leg Machine Cam` with `'Rack Cam'` ultimate fallback; zero `Auto`), `Auto-timer on check` (this card only), `Auto-timer by default` (master toggle), `Default duration`, `Rest-over chime`, `▶ Start <dur> now` (live mode).
    - `Move up`, `Move down`, `Records & history` (`#/strength/exercise/<id>`), `Remove exercise` (with toast `Undo`).
  - **Set Grid (`SET | PREVIOUS | LB/KG | REPS/SEC | [HOLD] | CAMERA | ✓`):**
    - Uses minimal geometric camera SVG (`LI.video` in `kit.ts`). Every exercise requires `>= 1` assigned station camera (`camsForExercise`, `ExRow.cams` / `SessionEx.cams`, with `'Rack Cam'` ultimate fallback; zero `Auto` mode or `primary`/`secondary` role distinction). Tapping an unlinked unchecked set opens `pickRecordCameraSheet` highlighting all assigned cameras and offering **`Record All Assigned`** when 2+ cameras are mapped (`cut_clips_multi` records every selected angle in parallel across shared physical or virtual `sourceSlug` streams); explicit picks update `se.cams`. Voice `"record"`, `"clip that"`, `"guest record"`, and TV replay resolve against `camsForExercise` (or `Rack Cam` fallback). Logging `✓` (manual or voice) auto-stops armed clips across all armed cameras (`45s` timeout + fast `-preset superfast -g 15 -bf 0` H.264 encode) and auto-clips `1RM–40RM` PRs (`gymCamAutoPr` -> `/api/clip/auto-pr`). OptiPlex dashboard (`/`) projects shared physical MJPEG feeds onto `<canvas>` cards (zero browser socket bloat across many views) and includes a **Full-Screen View Calibration Studio** (view switcher dropdown/`[`/`]`, 1×–8× zoom & pan, `Live Stream` / `1080p Still`, Option 2 **`v360` Virtual PTZ fisheye correction** `Defish` ON by default across Wyze Cam v3 streams at `130.8°` DFOV via FFmpeg `v360` + OpenCV `CV_16SC2` remap cache, interactive `Frame Crop (Blue)` handles & scrims, `90°` rotate, `-45°..+45°` `Angle`/`tilt` leveling + plumb grid overlay `G`, `Preview Cropped` `P`, up to 6 freeform 4-point quadrilateral `Mask Mirror (Red)` exclusion zones `exclusions`, and global lightweight Sobel+Hann `bumpAlertNtfy` camera-bump alert — with `autoLevel`, `realign`, AKAZE `driftAlert`, `refs/`, and `primary`/`secondary` roles removed).
    - **LAN Streaming, Watch-First Coach View, Smart Set Attach & OptiPlex Google Drive Backup (`video.ts`):** Zero permanent Gym-Cam MP4 bloat in Pixel IndexedDB (swept automatically on load). On home Wi-Fi, OptiPlex MP4s stream from `:8766` into a 6-clip RAM cache (`sessionFiles`) while copying every clip to Google Drive (`J:\My Drive\Backups\ArmoryFit Backup\Clips/<YYYY-MM-DD>/`) and refreshing `Armory_Cam_Preview.jpg`. Coach View defaults to clean **Watch mode** with `−5f/−1f/▶/+1f/+5f` stepping, **`0.25×/0.5×/1×/2×`** speeds (for fast rep-counting alongside an inline header `135 × 12 ✎` rep/weight editor), **`◀ / ▶` recorded-set stepping**, angle switching (`#vpAngleRow`), `📺 TV` casting, unified `Share ↗`, and a collapsible **`✂ Edit` drawer** holding permanent multi-angle MP4 trimming (`POST /api/clip/trim` via `trimSetClips`, updating OptiPlex + Drive + `index.jsonl` across all saved angles), synchronized `2-Wk Tape` `±5s` extension (`extendSetClips`), and room audio toggles (swipe-jog removed). Attaching a missed clip (`openSetVideoSheet`) uses `detectSmartSets` + `pickCandidateForSet`, streams smooth real `<video>` via `/api/tape/stream.mp4` (`0.25×–2×` speeds, `◀ Prev Set / Next Set ▶`, batch `⚡ Attach All N Sets` for `✓✓`/batch-checked exercises), and keeps `Scrub Tape` as manual fallback.
    - **Boostcamp-Style `✓✓` Batch Complete:** Exercise card headers show a `✓✓` pill whenever remaining unchecked sets are loggable (`canLog`), marking all remaining sets in one tap (`batchNow` timestamps + Undo toast).
    - On `ex.type === 'time'` exercises (`Triceps Isometric Hold`, etc.), unlogged rows expose an inline **`.shold` countdown button** (`▶ 45s` -> `0s`) that acquires `setKeepScreenOn(true)`, ticks down live, chimes + vibrates on zero, and auto-checks `✓` (`t-row` 7-column grid).
    - `snum` button (shows `W`, `D`, `F`, or working number + `★` PR badge, `@RPE`) -> **Set Options Sheet:** Set type (`Normal`, `Warm-up`, `Drop set`, `To failure`), Effort RPE (`6..10` in 0.5s or `–`), `Link or Record Video…`, `Delete set`.
    - Tap `PREVIOUS` cell -> copies last-session set values into inputs (`wAuto/rAuto = false`).
    - Direct numeric inputs with **floating keyboard dock** above virtual keyboard (`−10 −5 +5 +10` lb or `−5 −2.5 +2.5 +5` kg for weight; `8 10 12 15 −1 +1` for reps; `−15 −5 +5 +15` for time exercises; `+ LOG ✓` jumps to next unlogged set).
  - **Card Footer:** `− SET +` buttons (`removeLastSet` with toast `Undo`, `addSet` cloning last working set), plus conditional `Auto` pill (`showAutoTimer`) and `▶ m:ss` quick rest trigger (`showTimer`).
  - **Floating Rest Bar (`#restbar`):** Appears above dock whenever a countdown is active (`−15`, `+15`, `Skip`), turning red (`GO +m:ss`) after zero while triggering native `WorkoutChime` + vibration + minimized `RestOverlay`.
- **Footer CTA:** `+ Add Exercise` / `+ Add Next Exercise` banner (`picker.ts` multi-select + `+ Custom` builder), `Finish workout` (`Done` in edit mode), and a live **`Discard workout`** danger button (`discardCurrentWorkout()` -> `#/`). Unlogged sets trigger an explicit **"There are unfinished sets"** sheet (`Do later today`, `Do tomorrow`, `Delete unfinished sets & finish`, `Keep lifting`) without marking individual sets as skipped (`s.skipped` omitted on lift sessions; only whole scheduled gym sessions or Z5 workouts carry `(skipped)` status), before calling `active.finish()` (`bwKg ??= settings.weightKg`, `pruneUnlogged(s)`, saves IndexedDB, triggers `syncWorkout` -> `syncLiftWorkout`, navigates to `#/strength/summary/<id>`).

### 5.7 Remaining Strength & Utility Screens
- **`#/strength/summary/<id>` (`summary.ts`):** Title, clickable timestamp/duration pill (`#sumTimeBtn` -> `openEditTimeSheet` + `updateFinishedDuration`), 4-stat grid (`SETS`, `VOLUME`, `EXERCISES`, `PRs`), `NEW RECORDS` card (with clickable camera icon button on PRs that have linked video), Polar H10 `Z1–Z5` bar chart, live Intervals.icu sync status (`✓ Logged · Open` or error + `Retry now`), 8-word RPE grid (`3..10` -> calls `resyncSession()`), `Share lift card` (`1080×1350` PNG), `Save as a day` (if custom), `Done`.
- **`#/strength/history` & `#/strength/workout/<id>` (`history.ts`):** Navigable month grid with trained-day blue dots (`dayKey`), filterable workout feed. Workout detail view shows date, 4 stats (with tappable `TIME ✎` stat card to edit duration & compact HR samples), HR/kcal/RPE + Intervals link, note, per-exercise condensed header + set rows (warm-ups `W`, PR pills, clickable `▶` video buttons), `Do this workout again`, `Edit sets`, and `⋯` (`Edit workout time`, `Edit sets`, `Delete workout`).
- **`#/strength/progress` (`progress.ts`):** Week-by-week navigation (`This week`, `Last week`, …), 3-stat summary, `HARD SETS BY MUSCLE` across all 17 muscles (`1.0` primary / `0.5` secondary, `10–20/wk` reference lines), 12-week workouts bar chart, `YOUR LIFTS` e1RM table, `RECENT RECORDS`, horizontal `LIFT VIDEOS` reel (labeling Guest Clips as `Guest · <Cam>` / `Guest Clip`).
- **`#/strength/workout/<id>` & Coach View (`video.ts`):** Zero-Clutter workout detail & Coach View video player featuring frame jog (`−5f..+5f`), speed pills (`0.25×..2×`), `⇄ Compare PR` side-by-side form check (`findPrComparisonClip`, independent Left/Right per-clip scrubbers + 1-frame alignment, `🔒 Lock Here` biomechanics sync via `computeCompareSyncWindow`, draggable horizontal `📏 Line` depth guide, and `📺 TV` live freeze / aligned-loop mirror on `#wbReplay.dual`), `✂ Edit` drawer (`⚡ Tighten to lift` via `POST /api/clip/auto-trim` + permanent Drive-synced trim & 2-Wk Tape extension), `Share highlights` (OptiPlex-hosted clips only), and multi-angle switching.
- **`#/strength/exercises` & `#/strength/exercise/<id>` (`exercises.ts`, `exercise.ts`):** Instant search across name + haystack aliases with single-pass `countExerciseSessions()` caching (`calc.ts`), filter chips (`All`, `Done before`, muscle groups), `+ Custom` exercise creator/editor. Detail view shows muscle tags, 4 stats (`EST 1RM` or `BEST HOLD`, `HEAVIEST`, `SESSIONS`, `LAST`), `1RM–5RM` expandable to `12RM` + achieved `13RM–40RM` rep records table (tap row to jump to session or play video), Epley e1RM SVG chart (`3M`, `6M`, `1Y`, `All`), video thumbnails with `⇄ Compare vs PR` trigger, session history, per-exercise rest duration picker, and `⋯` menu (edit muscles/custom fields, archive/delete).
- **Route Code-Splitting (`main.ts`, `ui/lifts/index.ts`, `wallboard/sync.ts`):** Only `homeScreen` (`#/`) loads eagerly on startup; all secondary routes, `#/strength/*` sub-screens, and `WALLBOARD_HTML` lazy-load on navigation/sync to keep the entry bundle fast on Pixel cold start.
- **`#/strength/hr` (`strength.ts`):** **Ruck / Outdoor HR** Polar H10 logger with `PACK WEIGHT` selector (`No pack`, `20`, `30`, `35`, `45 lb` — default `35 lb`), `START RUCK · 35 LB` / `PAUSE`, `Z1–Z5` summary + Keytel kcal + TCX upload (`programId: 'ruck'` uploaded as Intervals.icu `type: 'Walk'`).
- **`#/strength/settings` (`ui/lifts/settings.ts`):** Units (`lb`/`kg`), Default rest (`0:30..5:00`), `Show timer button`, `Show auto-timer`, `Auto-timer` master switch (`setMasterRestAuto`), `Rest-over chime` + `Test`, Android `Floating timer overlay` unlock walkthrough (`App Info -> Allow restricted settings -> Overlay Toggle`), camera delay (`0/3/5/10 s`), linked video counter, Intervals sync status + `Retry now`, JSON `Export backup` (`{ app: "armory-lifts", v: 1, sessions, routines, exercises, videos }`) & `Import backup`.
- **`#/settings` (`ui/settings.ts`) & `#/wallboard` (`ui/wallboardPreview.ts`):** `AirBike FTP` (`80–450 W`), `Bodyweight` + live `#recHrBpm`, generalized `activePlan().title` rolling schedule card, `GYM DISPLAY & CAMERAS` (`Auto-Wake 32" TV on Workout` `wallboardRelayEnabled` + OptiPlex URL `:8766/wallboard`, `TV Preview & Controls ›` -> `#/wallboard` OptiPlex relay controls + live 16:9 preview + SSE auto-reconnect, `Gym Camera DVR` `gymCamEnabled`, `Auto-clip PR sets` `gymCamAutoPr`, `Lifting With a Buddy` `gymCamBuddyMode`, `Gym Camera DVR URL` `gymCamUrl` default `http://192.168.1.152:8766` with inline `Config ↗` link on home Wi-Fi or automatic offline `Realtime adjustments not available — Preview ↗` Google Drive composite link when away, & `Test Cam` probe), dedicated `VOICE COMMANDS` card (`Room Mic (OptiPlex PowerConf S330)` default ON, `Phone Mic (Pixel On-Device)` default OFF, `Spoken Voice Readback` `voiceReadback`, `Dual-Mic A/B Benchmark (Workout)` `voiceAbCompare` + live Catch % delta & `Run 10-Phrase Mic Shootout`, `Wake word`, live Room/Phone status, interactive phrase tester, custom user phrase aliases `voiceCustomAliases` per action slot, and clickable master command reference across all 10 command groups), Intervals `Athlete ID` / `API key`, `Rest day`, Z5 recovery, Metronome, Transition chime, Vibration, Cadence bar smoothing, Max HR, Forget sensors, Simulator, plus `ArmoryFit Backup` (`Back up now` / 8-way parallel `Restore backup`). Uses Armory dark `confirmSheet`/`toast`.
- **`#hrBody` Modal Sheet (`src/ui/hrSheet.ts`):** Opens from any screen's `[ ♥ HR ]` chip. Shows connection dot/device name, live zone pill, huge zone-colored BPM readout, 2-minute SVG area sparkline with recovery-threshold dashed line + 60s HR drop stats, `THIS WORKOUT` / `STRAP SESSION` `AVG HR` / `MAX HR` / `~KCAL`, `Z1–Z5` `TIME IN ZONE` bars, and contextual `Pair` / `Reconnect Polar H10` button.

---

## 6. Domain Algorithms & Calculation Rules

### Rolling Queue & Calendar Projection (`src/domain/plan.ts`)
- **`reconcileQueue()`:**
  1. Absorbs `doneEarly[slotKey]` into `completedSlots` when `stepIndex` reaches that step.
  2. Inspects non-Armory external Intervals.icu activities (e.g., MyWhoosh rides) since `min(stagedDate, today)` (`!external_id.startsWith('armory-') && !paired_event_id && !consumed.has(id)`): matches `carryOver` first, then unresolved current step slots (`activityMatchesSlot && !hasExplicitConflict`), then future steps if `matchesExplicitTag` succeeds (`routineTag` or `cardioTag`).
  3. Advances `stepIndex` whenever every slot of `plan.steps[stepIndex]` is either in `completedSlots`, `skippedSlots`, `removedSlots`, or `carryOver` (looping over consecutive steps whose slots were already finished/resolved early), setting `stagedDate = nextTrainingDate(tomorrow, restDay)`.
  4. Rolls uncompleted `extras` (`date < today`) forward onto `today`.
- **`projectPlan()`:** Renders past steps (`done` / `skipped` / `removed` using `stepDates` / `skippedSlots` / `removedSlots`), `current` step (`slotDates` override or `stagedDate`/`today`), early-resolved future steps (`early` / `skipped` / `removed`), and remaining `upcoming` steps spaced cleanly across consecutive dates skipping `restDay`.

### Strength Auto-Fill, Forward-Fill, PRs & Volume (`src/lifts/logic.ts`, `calc.ts`, `summary.ts`)
- **Canonical Storage:** All loads in `kg` (`KG_PER_LB = 0.45359237`); `toDisplay()` rounds to `0.1` so `lb` round-trips cleanly.
- **Auto-Fill & Forward-Fill:** `buildExercise()` pre-fills each set from matching set order (`warm-ups <-> warm-ups`, `working <-> working`) of `previousPerformance()`, marking `wAuto`/`rAuto = true` (extra sets repeat the final previous working set; `triceps-isometric-hold` defaults to `45s` `rAuto`). Editing weight/reps clears `Auto` on that cell and flows forward into subsequent unlogged `Auto` / empty cells only; clearing an input clears subsequent untouched `Auto` cells.
- **PRs & Rep Records (`calc.ts`):** Chronologically sorted sessions; warm-ups (`kind === 'w'`) and `time` exercises excluded from load PRs; Epley `e1rm()` remains capped at `MAX_RM = 12`. True Rep-Max PRs & `repBests()` track `1RM–40RM` (`PR_MAX_REPS = 40`) with zero volume-only PRs: a logged working set with `reps <= PR_MAX_REPS` is a PR for `n = Math.min(PR_MAX_REPS, reps)` reps iff the athlete had at least one prior session for that exercise AND load strictly exceeds the prior heaviest weight lifted for `>= n` reps (ties keep the earliest session; unweighted bodyweight sets can still earn rep-count PRs via `0 kg` load vs higher rep counts).
- **Intervals Description (`intervalsDescription` in `src/lifts/summary.ts`):**
  ```text
  Armory Fit · Upper 1
  52 min · 8 sets · 10,095 lb · 1 PR

  Triceps Isometric Hold: 2×45s @ 50 lb
  Barbell Bench Press: 185×12 · 225×8 · 225×7 lb  ★ 8RM PR
  Smith Machine Row: 3×15 @ 100 lb

  avg HR 118 · max HR 151 · ~310 kcal · RPE 8/10
  ```

---

## 7. Native Android Foreground Service & Media Bridge

| Java Class | Responsibility |
| :--- | :--- |
| `MainActivity` | Registers `WorkoutServicePlugin`, requests Android 13+ `POST_NOTIFICATIONS`, tracks foreground/background visibility via `WorkoutServicePlugin.setAppVisible()`. |
| `WorkoutForegroundService` | Sticky `FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE` notification (`WorkoutNotif` using monochrome white vector `ic_stat_armory.xml`), acquires `PowerManager.PARTIAL_WAKE_LOCK`, runs live chronometer, tracks rest-timer end elapsed timestamp, fires `WorkoutChime.playCached()` + `vibrateRestDone()` + `emitRestSync("fired", ...)`, stops `WorkoutMetronome` in `onDestroy()`, manages minimized `RestOverlay`. |
| `WorkoutChime` | Caches PCM WAV in app cache, plays via `MediaPlayer` with `AudioAttributes.USAGE_MEDIA` and `AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK` so Bluetooth audio ducks during the 3-ding chime and resumes smoothly. |
| `WorkoutMetronome` | Drift-free native `SoundPool` (`USAGE_MEDIA` + `CONTENT_TYPE_SONIFICATION`) cadence clicker scheduled on `SystemClock.uptimeMillis()`, mixing accented/sub-beat cached click WAVs over Bluetooth without acquiring `AudioFocus`. |
| `VoiceRecognitionManager` | Foreground-only Android `SpeechRecognizer` explicitly bound to Google Speech Services (`com.google.android.tts` / `GoogleTTSRecognitionService`) with default-service fallback so Pixel `AiAiSpeechRecognitionService` does not deadlock; reads both `RESULTS_RECOGNITION` N-best candidates and `UNSTABLE_TEXT` live partials, pauses cleanly around TTS readback (`pauseForTts`/`resumeAfterTts`), logs lifecycle under `ArmoryVoice`, preserves truthful `active` state, and re-arms after `WorkoutChime` focus release. |
| `VoiceSpeaker` | Android `TextToSpeech` spoken confirmation engine (`USAGE_MEDIA` + `AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK`, `1.12x` speech rate) delivering concise readbacks (`"For 10, got it"`, `"Didn't catch that"`) while muting/resuming `VoiceRecognitionManager` around every utterance via `UtteranceProgressListener` + bounded timeout, with `shutdown()` teardown on `forceClose` / `handleOnDestroy`. |
| `RestOverlay` | System overlay pill (`SYSTEM_ALERT_WINDOW`) displayed only while `appVisible == false` and `restActive == true`; supports tap-to-open-app, `−15`, `+15`, and `Skip` syncing back to `session.ts`. |
| `LocalMediaServer` | Loopback-only (`127.0.0.1`, ephemeral port) HTTP `206 Partial Content` byte-range server streaming `content://` `ParcelFileDescriptor`s via `FileChannel.position` for in-app WebView `<video>` playback, slow-mo, and frame stepping with zero file copies (`416` on malformed ranges). |
| `Mp4Trimmer` | Hardware-native Jetpack `Media3 Transformer` (`1.5.1`) MP4 trimmer with `setStartsAtKeyFrame(false)` for frame-exact cuts and OpenGL HDR-to-SDR tone-mapping (`Composition.HDR_MODE_TONE_MAP_HDR_TO_SDR_USING_OPEN_GL` -> H.264), falling back cleanly to `MediaExtractor` + `MediaMuxer` stream-copy if needed. |
| `WorkoutServicePlugin` | Exposes `@PluginMethod`s (`start`, `update`, `stop`, `setRest`, `clearRest`, `canOverlay`, `requestOverlayPermission`, `openAppSettings`, `setKeepScreenOn` with foreground re-apply persistence, `setMetronome`, `setVoiceListening` incl. `forceRestart`, `getVoiceStatus`, `ensureVoicePermission`, `speakVoice`, `launchVideoCamera`, `recordVideo` (1-step `ACTION_VIDEO_CAPTURE`), `listDeviceVideos` (`READ_MEDIA_VIDEO` + `DATE_MODIFIED DESC`), `pickDcimVideo`, `openVideoUri`, `getPlayableVideoUrl`, `exportVideo`, `playChime`, `writeBackupFile`, `pickBackupFile` async ContentResolver read, `updateCalendarWidget`, `checkAppUpdate`, `downloadAppUpdate`, `installAppUpdate`, `openInstallPermissionSettings`, `forceClose`) + `handleOnDestroy()` bridge cleanup. |
| `AppUpdater` & `AppUpdateReceiver` | Checks GitHub Releases (`releases/latest` HEAD redirect + API fallback) on a background daemon executor, streams & verifies `armory-fit.apk` in `cacheDir/updates/`, installs via `PackageInstaller.Session` (`USER_ACTION_NOT_REQUIRED` + `setRequestUpdateOwnership(true)` with `FileProvider` `ACTION_VIEW` fallback), forwards `STATUS_PENDING_USER_ACTION` prompts, and handles `MY_PACKAGE_REPLACED` cleanup/notification/relaunch. |
| `ArmoryWeekWidgetProvider` | Full-page Sun–Sat home screen `AppWidgetProvider` (`widget_armory_week.xml`) storing cached multi-week JSON in `armory_widget_prefs`, handling `‹` / `›` / `Today` navigation, `setAndAllowWhileIdle` midnight auto-rollover, and `armory://open?date=YYYY-MM-DD` / `armory://open?route=review` deep links. |

---

## 8. Unit Test Suites & Release Verification

| Suite | Coverage |
| :--- | :--- |
| `tests/domain.test.ts` | `airbikeCurve`, `programs` scaling, `timeline`/`engine` (incl. `hydratePaused`), `gateOpen`, `pacerDecision`/`cueFor`/`hrCue`, `repStats`, `profileBar`, `arrange`/reordering. |
| `tests/lifts.test.ts` | 125+ library integrity, unit conversion, auto-fill/forward-fill, lift session pause/resume elapsed exclusion, superset brackets & auto-rest rules, `collectUnfinishedItems` + `pruneUnlogged` (zero set-level `skipped`), Epley e1RM (`MAX_RM = 12`), `1RM–40RM` `repBests` & PRs (`PR_MAX_REPS = 40`, zero volume PRs), `trimmer.ts` active-edge Left/Right bar + `±5f/±1f` + Thumb Jog state machine, `boostcampSeed.ts` 136-session integrity + `PHASE1_ROUTINES` `PREVIOUS` + SBD rep maxes, muscle sets, `intervalsDescription`, `mp4` mvhd parser, `deriveDriveUrl`, `parentHash`. |
| `tests/voice-wallboard.test.ts` | `plannedSetSequence` superset interleaving (`1 -> 2A -> 2B -> 2A -> 2B`), `resolveTargetSet`, `advanceCursorAfterLog`, `jumpToExerciseCursor`, `applyAddSet`, `applyAddSetToLastEx`, `applyDeleteEmptySets`, `parseVoiceTranscript` (incl. `cam_arm` & `cam_clip_last`), `resolvePrescription` (`RPE`, `% 1RM`, fixed/ramp `setsRx`), `buildWallboardSnapshot` (`lift`/`cardio`/`standby` + 2-line right roadmap + HR readiness), `WALLBOARD_HTML` checkbox & layout checks, `#/wallboard` routing. |
| `tests/lifts-intervals.test.ts` | `createManualActivity` & `patchActivity` payloads/headers/error handling. |
| `tests/plan.test.ts` | `reconcileQueue`, `projectPlan`, `todayItemsFromQueue`, `buildWeekGlimpse`, `restDay` skipping, skipped slots & carry-overs, MyWhoosh conflict matching. |
| `tests/weeklyReview.test.ts` | `appendScheduleEvents`, passive `missed_rollover`, Sun–Sat `buildWeeklyReport`, 4-week `buildWeekPulse`, 6-week 3-tier `analyzePatterns` (noise vs watchlist vs confirmed). |
| `tests/widgetSync.test.ts` | `buildWidgetCalendarPayload` 7-week Sun–Sat payload, concise titles, moved/done/skipped/rest states. |
| `tests/ui-domain.test.ts` | `WindowAvg`, `RPE_STEPS`, `buildTcx`, `msUntilNextLocalMidnight`, `hrDropStats`, `groupDayLogs`, `todayCompletedItems`, `renderDayZoomCard` (completed, schedule/Z5 skipped badges, extras, shift/today pills). |
| `tests/recorder-energy.test.ts` | `Recorder` 5 Hz averaging & backfill, Keytel energy math. |
| `tests/parsers.test.ts` | BLE `0x2A37` HR + NUS `LineBuffer` + `parseBikeLine` (including `fan`, `rfan`, `pls`, `dt`, `ratio`) + `summarize`. |
| `tests/modal-backdrop.test.ts` | Modal inert focus safety & backdrop dismiss behavior. |
| `tests/backup.test.ts` | ArmoryFit v2 & legacy v1 backup serialization & restore validation. |

Always run before committing & publishing:
```powershell
npx tsc --noEmit && npm test
npm run build && npm test
.\scripts\android.ps1 -NoBump -Publish
```

---

## 9. OptiPlex ArmoryCam Hub & 24/7 Hybrid NVR (`server/armory_cam/`)

- **Workouts (Live / On-Demand on `N:` NVMe):** When a workout or live UI preview is active, `armory_cam_server.py` captures 2-second `.ts` segments (`N:\ArmoryCam\ring\` → `tapes/<sessionId>/`), 6 fps MJPEG previews, OpenCV motion energy, SQLite `thumbs/YYYY-MM-DD.db` (`ThumbStore`), and activity-gated S330 room audio (`N:\ArmoryCam\audio_tapes\`).
- **Idle 24/7 Raw Capture (`S:\ArmoryCam_Raw247\` on `S:` HDD):** When `backup247Enabled=true` and no workout/live demand is active, `_backup_capture_loop()` runs pure `-c:v copy -c:a copy` 5-minute `.ts` chunks on `S:` HDD for **only the 2 physical cameras** (`Rack Cam`, `Smith Cam`) (0% GPU, <1% CPU, zero `N:` NVMe writes), while `RoomAudioRecorder` writes continuous 60-second `raw_aud_*.m4a` chunks into `S:\ArmoryCam_Raw247\s330_audio\YYYY-MM-DD\`. Capture workers stop conflicting processes before handoff so cameras never see dual concurrent `/ch0` RTSP clients.
- **1:00 AM Nightly 2-Cam Compactor (`nightly_motion_compactor.py` + `ArmoryCamNightlyCompact` task):** Scans raw `.ts` chunks strictly on the **2 physical full-frame cameras** (`roi=(0,0,1,1)`, never the 5 virtual workout views) via 4-way parallel CUDA `-skip_frame nokey` decode (CPU fallback), caches `480×270` Q75 keyframes, skips chunks inside existing workout intervals, keeps **all** motion windows (preserving non-person events alongside batched CUDA `yolo11n-pose.pt` `personDetected` / `personPeakMs` tags), muxes wall-clock S330 room audio (with camera audio fallback) directly into self-contained 2s `.ts` segments in `tapes/motion_YYYY-MM-DD/` (reading exact durations from `-segment_list csv` instead of spawning per-segment `ffprobe`), writes `"cropKey": "full"` in `motion_v2.json`, populates `thumbs/YYYY-MM-DD.db`, and deletes completed past-day raw chunks (with a 90 GB safety cap).
- **Discrete NVR Consoles (`/#security` vs `/#footage`) & `raw=1` Endpoints:** `/#security` provides a dedicated 2-camera full-frame NVR with `Rack Cam | Smith Cam | Dual View` lockstep scrubbing/playback (`?source=motion&raw=1` uncropped 16:9 frames, packs, streams, and incident clip exports), single-stream baked-in S330 audio via `stream_tape_fmp4()` (`X-Stream-Has-Audio: 1`), Cyan (`#38bdf8`) Person vs Amber (`#f59e0b`) Non-Person motion timeline bars, `All / Person / Other` and `Both Cams / Rack Cam / Smith Cam` filters, Frigate-style visual cards, and `⚡ Scan Today` (`POST /api/backup247/compact`).
- **GymCam Film Room (`/#footage`) & 3-Layer Smart Set Detection (`bar_tracker.py`):** Defaults to `source=workout` with mtime-cached `list_tapes()` + `tape_timeline()` (`< 20 ms` warm including `hasAudio` and `savedClips` overlay) plus background workout burst thumbnail pre-warming. Features Single vs `Compare 2 Angles` lockstep stage, gold saved-set timeline markers, 1-row lifting transport (`-1f`/`+1f` frame jog, `0.25×/0.5×/1×/2×` speed pills, `🔁` A–B Loop, `📺 TV` casting via `POST /api/wallboard/replay`), tabbed sidebar (`🏋️ Sets` vs `⚡ Motion` with collapsible filters), saved-clip playback banner, and filterable Visual Clip Vault backed by cached `GET /api/clip/thumb`. `GET /api/sets/detect` combines logbook window scoping, calibrated `STATION_ROIS` (`rack_barbell`, `smith_bar`, `cable_stack*`, `marcy_cable_stack*`, `chest_fly_cam`, `leg_machine`) + dumbbell-stand unrack (`db_rack`/`db_floor`) / CUDA `yolo11n-pose.pt` wrist rep-cycle splitting (`detect_station_sets_for_video`, cached per segment signature in `smart_sets_v1.json`), and tightened 10s motion fallback (`cluster_motion_bursts` `3.5s` merge gap), while `POST /api/clip/trim` performs permanent atomic FFmpeg trims synced to Google Drive & `clips/index.jsonl`.

## Global Month Calendar & Ruck modality (v0.116)
- `#/calendar` (`src/ui/calendar.ts`): Sun-first month grid opened by tapping the week-span header on Home. Dots: Strength blue, Cardio (AirBike/Spin/Treadmill) green, Ruck amber; solid = logged, hollow = planned; tap a day -> `#/?date=YYYY-MM-DD`.
- Ruck is a 5th global modality (home dock button -> `#/strength/hr`); ruck sessions no longer list in Strength History (they show on the calendar/Day Zoom).


## Ruck planned slot (v0.117)
- Phase 1 Day 6 has a 2nd slot `Ruck` (`equipment:'strength'`, `programId:'ruck'`, `modalityOf`->`ruck`; use `isLiftItem`/`isRuckItem` in `plan.ts`, never `equipment==='strength'` alone). Launches `#/strength/hr?pick=<slotKey>`; saved meta carries `planSlot` so finishing marks the slot done. Walk/Hike activities match it.
- Targets (`src/domain/ruckTarget.ts`, `armory.ruck.target.v1`): mode outdoor/indoor, minutes, miles, packLb; editable on the ruck screen. GPS route + treadmill link: see docs/TODO.md.


## Outdoor ruck GPS (v0.118)
- `@capacitor/geolocation` watch -> `src/workout/gps.ts` (`GpsTracker`) -> pure `src/domain/gps.ts` (`TrackAccumulator`: drops acc>35 m, <4 m jitter, >8 m/s teleports; distance only while running). `Recorder.gpsSource` writes `lat/lon/alt` + cumulative `dist` into 1 Hz samples; `meta.distanceM` set on finalize.
- TCX (`kind:'hr'`) carries Position/Altitude/Distance so Intervals.icu shows the map + distance; type patched to Walk. Route SVG (`src/domain/route.ts`) on ruck summary + `#/airbike/w/<id>`; share card gets DISTANCE tile + ROUTE panel.
- Android: `ACCESS_FINE/COARSE_LOCATION` + `FOREGROUND_SERVICE_LOCATION`; `WorkoutForegroundService` adds the `location` FGS type only when location is granted (permission requested at START, before the service starts). Indoor mode = no GPS (treadmill link pending ESP32).
