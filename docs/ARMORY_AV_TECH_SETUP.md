# The Armory — A/V, Compute, Network & Display Setup

Living hardware/A/V topology reference for Dave's home gym (**The Armory**) so Armory Fit telemetry, camera DVR, and the dedicated 32" Wallboard integrate cleanly with existing screens and audio.

---

## 1. Core App & Network Constraints

- **Primary Training Controller:** **Armory Fit** runs strictly as a native Android APK (`com.froriep.armoryfit`) on Dave's **Google Pixel**.
- **Gym Wi-Fi & Static/Reserved Hosts:**
  - `192.168.1.152` — **Dell OptiPlex** (`i7-4790` / `GTX 1650`, `S:\` `500 GB`, Windows daily driver, **never sleeps**). Runs `ArmoryCamDVR` on port `8766` (scheduled logon task, zero UAC) and **Apollo `v0.4.6`** (`sunshine.conf` locked with `dd_{configuration,resolution,refresh_rate,hdr}_option = disabled` so remote sessions never blank or alter the physical Hisense 4K display). Connected locally to Hisense HDMI 1 + desk keyboard/mouse + **Anker PowerConf S330** USB speakerphone (`Room Voice Mic` + Windows dictation).
  - `192.168.1.15` — **Denon AVR-3313CI** on wired Ethernet (single persistent Telnet `:23` daemon in `service_hub.py`, HTTP `:80` `/goform/...`, UPnP `:8080`).
  - `192.168.1.151` — **Fire TV Cube** (ADB `:5555`, YouTube LAN DIAL `:8009` + Lounge queue/transport, and `ArmoryAudioService` mixer APK on `:8767`).
  - `192.168.1.230` — **Hisense 43" 43E6QF** Main TV (ADB `:5555`, MAC `bc:09:b9:e7:35:26`, `HDMI 1` OptiPlex / `HDMI 2` Denon / `Home` native Fire TV apps + Optical Out).
  - `192.168.1.220` — **TCL Roku TV (`1080p`)** SmartSpin TV (Roku ECP `:8060`, MAC `44:d8:78:7c:70:99`, `InputHDMI1`).
  - `192.168.1.13` — **Armory-Rack** Wyze Cam v3 (`Thingino` open firmware, `1920×1080 H.264 High @ 6 Mbps CBR, 24 fps ISP lock + AAC 48 kHz`, `60 Hz` anti-flicker / zero `120 Hz` beat, `stream1` off, `rtsp://.../ch0`).
  - `192.168.1.14` — **Armory-Smith** Wyze Cam v3 (`Thingino` open firmware, `1920×1080 H.264 High @ 6 Mbps CBR, 24 fps ISP lock + AAC 48 kHz`, `60 Hz` anti-flicker / zero `120 Hz` beat, `stream1` off, `rtsp://.../ch0`).
  - `192.168.1.204` — **Armory Wallboard** 32" Toshiba Fire TV Edition (`TF-32A710U21` / `AFTBAMR311`, ADB `:5555`, Wi-Fi MAC `08:97:98:1f:4c:2b`, Ethernet MAC `08:97:98:22:59:6b`, attached wireless USB keyboard & mouse via Logitech `046d:c534`; no physical Fire TV remote).
  - **Shelly / FX HTTP Hooks:** Dual-zone Rack & Smith lights + fogger URLs configured in `S:\ArmoryCam\shows.json` (`fxHooks`).
- **Phone Usage During Training:** Pixel stays close to Dave to log sets and push live state to OptiPlex `:8766`.

---

## 2. Live A/V & Display Topology

```text
[ OptiPlex 192.168.1.152 ] ───HDMI──────────────────────────────────────▶ [ Hisense 43" 43E6QF (HDMI 1) ]
  │ (ArmoryCamDVR :8766)                                                           ▲
  │  ├── Dual Wyze Cam v3 (.13 Rack / .14 Smith) ──RTSP──▶ 24/7 Ring + Clips       │ HDMI Out 1 (4K/1080p)
  │  ├── /wallboard Relay + WoL/ADB ───────▶ [ 32" Fire TV .204 (Kiosk APK) ]      │
  │  └── [ Anker PowerConf S330 (USB) ] ──▶ Room Mic SSE (/api/voice/*) + Win+H    │
                                                                                   │
[ Fire TV Cube ] ──HDMI──▶ [ Denon AVR-3313CI (192.168.1.15, Multi-Ch Stereo) ] ───┴──▶ HDMI Out 2: [ TCL Roku TV (1080p) ]
                                    │
                                    └──▶ 4× Corner Tower Speakers + 1× Center Channel (over treadmill)
```

- **Main Displays (Dual HDMI Out `Auto(Dual)` on Denon):**
  - **Monitor 1:** **Hisense 43" E6 Cinema Series 4K Fire TV (`43E6QF`, 2025)** (`HDMI 1 = OptiPlex`, `HDMI 2 = Denon Out 1`, `HDMI 3 = eARC`, plus Optical Out).
  - **Monitor 2:** **TCL Roku TV (`1080p`)** mirroring `Fire TV Cube -> Denon`.
- **Receiver & Input-Routing Notes (`192.168.1.15`):**
  - Driving **Bi-Amp Fronts + Center + Surrounds** with 4 canonical presets (`Music 5ch`, `TV / Movie`, `Treadmill`, `Night`; Audyssey MultEQ/DynEQ/DynVol intentionally `OFF` — no calibration mic and current sound is dialed in).
  - **80/20 Input Workflow (Never Forces Optical):**
    - **Treadmill / Indoor Ruck start** always pushes Hisense to native **Fire TV Home** (`KEYCODE_HOME`) and sets Denon to `Treadmill` audio preset without forcing Denon Optical.
    - **Music 5ch / Multichannel** (Room pill, `/denon`, Jarvis `"music mode"` / `"multichannel"` / `"back to Cube"`, Strength/AirBike start, or post-cardio revert) always returns Denon input to **Fire TV Cube (`SIMPLAY`)** (exiting AirPlay or Optical cleanly) and pulls Hisense from Home back to **HDMI 2 (Cube)** while leaving **HDMI 1 (OptiPlex)** untouched if you are computing.
    - **Room Pill & `/denon` Hisense Selector:** 1-tap `OptiPlex` (`HDMI 1`) / `Fire TV Cube` (`HDMI 2`) / `Hisense` (`Home`) switching alongside Denon Monitor Out.
  - **Cube YouTube Music & Voice Transport:** Wallboard Music sidebar defaults to **Fire TV Cube** (`Cube | PC` toggle) via LAN DIAL `:8009` + YouTube Lounge (`pyytlounge`, kept alive while Denon is ON, disconnects on Close Gym or 45 s after Denon standby). **Open Gym** auto-starts a fresh non-repeating YouTube Premium music-video mix on the Cube (skipping if Cube is already playing). Jarvis `next`/`prev`/`pause`/`resume`/`restart` use YouTube Lounge first with automatic ADB keyevent fallback for Netflix/Prime/Spotify.
  - Switching the Hisense to `HDMI 1` (OptiPlex) leaves `Fire TV Cube -> Denon -> Towers/TCL` playing uninterrupted.

---

## 3. Standalone 32" Fire TV Wallboard (`TF-32A710U21` · `com.froriep.armorywallboard`)

Instead of pointing the 32" TV at the Pixel's changing DHCP IP (`:8765`), the 32" Toshiba Fire TV Edition (**`Armory Wallboard`**, model `TF-32A710U21` / `AFTBAMR311`, `192.168.1.204:5555`, Wi-Fi MAC `08:97:98:1f:4c:2b`, Ethernet MAC `08:97:98:22:59:6b`) runs the standalone fullscreen **`Armory Wallboard`** kiosk APK (`wallboard-tv/`, `com.froriep.armorywallboard/.WallboardActivity`) pointed permanently at the always-on **OptiPlex relay (`http://192.168.1.152:8766/wallboard`)**:

1. **Workout Start on Pixel (`v0.61+`):** When Dave hits **Start Workout** (Lift, AirBike, or Spin), Armory Fit pushes live `WallboardState` (`HR`, `rest timer`, `1A <-> 1B` superset progression, watts/RPM) to OptiPlex `:8766/api/wallboard/wake`.
2. **OptiPlex WoL + ADB Auto-Wake:** OptiPlex spawns `adb.exe` silently (`CREATE_NO_WINDOW`) over LAN (`adb connect 192.168.1.204:5555`). If deep sleep caused `adbd` to go offline, `FireTvAdbController` fires Wake-on-LAN magic packets to `08:97:98:1f:4c:2b` / `08:97:98:22:59:6b` and retries ADB connect; once connected, it sends `KEYCODE_WAKEUP`, locks `screensaver_enabled = 0`, `sleep_timeout = 0`, and `wifi_sleep_policy = 2`, and launches `com.froriep.armorywallboard/.WallboardActivity` (`singleTask` fullscreen WebView, `FLAG_KEEP_SCREEN_ON`, zero URL bar, zero cursor, 3 s auto-retry, live SSE updates).
3. **Auto-Sleep When Done:** Finishing or pausing a workout schedules `KEYCODE_SLEEP` after `30 s` (and restores `screensaver_enabled = 1`), with a `10 min` idle watchdog if Wi-Fi drops.
4. **Device Hardening & Input Hardware:** Family-room bloatware disabled (`D181`), `str.auto_wake_up_enabled = 1`, `str.auto_wake_up_always = 1`, and `wifi_sleep_policy = 2` applied on the TV. **No physical Fire TV remote** (never ask Dave to use a remote); controlled locally via an attached **wireless USB keyboard & mouse** (Logitech `046d:c534` receiver). If `adbd` ever wedges, power-cycle via the TV's physical power button or unplug/replug, and ensure every ADB caller runs `adb disconnect 192.168.1.204:5555` before the TV sleeps.

### One-Time 32" Fire TV Re-Setup / Recovery Reference
1. **Stuck `adbd` / Offline Recovery:** Power-cycle the 32" Toshiba TV via its physical power button or unplug/replug the power cord.
2. **Fresh Factory Re-Setup Only** *(navigate with attached wireless USB keyboard/mouse — no Fire TV remote)*: Reserve `192.168.1.204` in router DHCP, enable Developer Options -> ADB Debugging, and install the kiosk APK via `.\wallboard-tv\build_wallboard_apk.ps1 -Install -Serial 192.168.1.204:5555` (uses `wallboard-tv/` without touching `android/` or Pixel `rev.json`), or pair in `http://192.168.1.152:8766/` -> **32" Fire TV Wallboard**.

---

## 4. Room Voice Mic Hardware & Acoustics

- **Hardware:** **Anker PowerConf S330** (USB to OptiPlex `192.168.1.152`) + **`ArmoryClicker`** (`192.168.1.34`, chest-strap I2S mic PTT; see [clicker.md](./context/clicker.md) and [ARMORY_CLICKER_MASTER_REFERENCE.md](./ARMORY_CLICKER_MASTER_REFERENCE.md)).
- **Live Voice Engine Config:** Active ASR models, wake-word mode, TTS voice, and Denon ducking settings are maintained exclusively in [strength_ui.md](./context/strength_ui.md) (do not duplicate live tuning here).
- **Ceiling vs. Walking Desk Acoustics Notes:** Moving the S330 from desk height to the ceiling behind the walking desk adds path distance (~2–4 ft → ~7–9 ft); if ceiling height picks up extra motor hum or misses quiet commands, check the **Room Voice Mic** live meter at `http://192.168.1.152:8766/` and trim `vadThreshold` (`0.45 -> 0.35`).

---

## 5. Active BLE Cardio & Strength Sensors

- **Polar H10**, **Assault AirBike Elite (`AssaultBike`)**, **Bowflex C7 + `SS2K_Tuner`**, and **Horizon T101 Treadmill (`Horizon T101 Pod`)** — live BLE UUIDs, IPs, calibration ratios, and firmware details are maintained exclusively in [cardio_hardware.md](./context/cardio_hardware.md).
