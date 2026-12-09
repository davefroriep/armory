# Cardio & Gym Hardware — Subsystem Truth Card

## Active Reality
- **Assault AirBike Elite:** `AssaultBike` XIAO ESP32-C6 (`192.168.1.240` / `AssaultBike.local`), 5 Hz BLE NUS (`6E400001-...`) + passive FTMS, calibrated `ratio = 11.1100` (FTP `182 W` / `50.6 RPM`, Z2 `~131 W`, Z5 `218–252 W`).
- **Horizon T101 & Run Modes (`Run`):** `Horizon T101 Pod` XIAO ESP32-C6 (`192.168.1.9` / `Treadmill-C6-Pod.local`), FTMS `0x2ACD` + RSC `0x2A53` (`speed_scale = 1.0525`, `47.36 mm` eff Ø, `116"` belt), `WIFI_PS_MIN_MODEM` + loop BLE re-adv + `/diag` Hall alignment logger, and automatic 1 Hz LAN HTTP failover (`http://192.168.1.9/api/telemetry`) whenever BLE goes stale (`>= 4 s`). The `Run` top-bar Source Pill switches cleanly between **Smart Tread (T101 / FTMS)**, **Manual Tread (Prescribed Pace)** for non-smart/hotel treadmills, and **Outdoor GPS Run** (`Run` on Intervals.icu + full-bleed GPS map share card). Powers both `Run` (`#/treadmill`) and Indoor Ruck (`#/strength/hr`) with Pandolf load-carriage kcal and TV Wallboard Ruck Coach.
- **Polar H10:** Primary 1 Hz HR strap (`0x180D / 0x2A37`, Dual-BLE) with 10 s silence watchdog (`PolarLink`) for Strength, Cardio, and Outdoor Ruck (`v0.118` GPS TCX + route).
- **Spin & Treadmill:** Bowflex C7 + `SS2K_Tuner` ESP32-WROOM (calibration pending, target MyWhoosh Z2 `128–130 W @ 82–88 RPM`, MyWhoosh reconciles via `fetchActivities`); Production left-exit PETG USB-C docks (`hardware/cardio_phone_docks/`): `AirBike v1.5` (full-width pocket Base + `17.05 mm` exposed-tip Cap + `R13`/`82.94 mm` + `2.5 mm` right button relief), `Horizon T101 v1.4` (2-piece `14.5 mm` open-back `86.44 mm`/`R8.5`), and adjustable `Horizon T101 Flex v1.0` (`+25 mm` tall `54 mm` arms, `1.5 mm` print-in-place flex cheeks at `79.60 mm` resting crown above `0–20 mm` `86.44 mm` flare zone + standalone `5 mm` pocket test slice); Spin Bike flush handlebar tray pending `S1–S6`.

## Locked Preferences & Invariants
- Removing Samsung Watch during Strength lifting is preferred (Polar H10 1 Hz beats Watch 1-min CSV).
- When cardio is dual-logged on Armory Fit + Samsung Watch, keep Armory Fit as master and delete duplicate Watch `VirtualRide` on Intervals.icu so ATL/CTL aren't double-counted.
- **Cardio TV Wallboard HUD** runs via OptiPlex `:8766/wallboard` with zone-matched HR colors (`v0.171`), and `RoomRelayBridge` continues 1 Hz live Wallboard state pushes natively when minimized (`v0.175`).
- **Background Cardio Timer, Pill & SS2K Auto-ERG:** Native `WorkoutForegroundService` runs timed cardio schedules, 5s pre-warnings + transition/finish chimes, `CardioOverlay` top pill, and direct `NativeBleBridge` `SET_MODE:1`/`SET_WATTS` writes when minimized (`v0.173`).
- **Background Telemetry Ring Buffer (`NativeTelemetryTap`) & Global `WorkoutKeepAlive`:** Native Java wraps `@capacitor-community/bluetooth-le` notification callbacks into a 4h HR + machine telemetry ring buffer (`v0.174`), while `WorkoutKeepAlive` (`src/workout/keepAlive.ts`) + `WorkoutForegroundService` (8h `PARTIAL_WAKE_LOCK` + `WifiLock` + native `FLAG_KEEP_SCREEN_ON` sync + 12s resume grace against false BLE watchdog kills + Unrestricted battery guard) keep BLE hot and screens awake across AirBike, Spin, Treadmill, Strength, and Indoor/Outdoor Ruck until finished.
- AirBike/Spin program-list reset lives inside reorder mode, not General Settings (`6afc48a4`).

## Dead Ends / Retired — DO NOT RESURRECT
- No BLE simulator in Settings (`6afc48a4`); no GitHub Pages PWA (native Android APK only).
- When AirBike BLE drops, check USB power cable / `http://192.168.1.240/api/telemetry` first before touching BLE code.
