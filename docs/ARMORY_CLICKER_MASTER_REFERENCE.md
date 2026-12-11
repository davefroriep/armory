# ArmoryClicker — Master Engineering & Audio Reference (`Rev v3.4.7` / `CAD v3.13`)

Authoritative, permanent reference for **ArmoryClicker** — Dave Froriep's chest-strap Wi-Fi button & push-to-talk lavalier microphone pod (`hardware/armory_strap_button/`) and its OptiPlex capture/ASR pipeline (`server/armory_cam/`).

> **Purpose of this document:** Lock down every hardware pinout, acoustic measurement, firmware timing, server DSP rule, and empirical benchmark in one place so future sessions **never re-test settled choices or chase diminishing-returns tweaks**.

> Related docs:
> - CAD & BOM Spec (`v3.13`): [armory_strap_button_spec.md](../hardware/armory_strap_button/armory_strap_button_spec.md)
> - Armory Fit Tech Reference: [ARMORY_FIT_TECHNICAL_REFERENCE.md](./ARMORY_FIT_TECHNICAL_REFERENCE.md)
> - A/V & Room Voice Setup: [ARMORY_AV_TECH_SETUP.md](./ARMORY_AV_TECH_SETUP.md)

---

## 1. Identity, Network & Current Production State

| Parameter | Production Value | Notes |
|---|---|---|
| **Device / mDNS** | `ArmoryClicker` / `armoryclicker.local` | Defined in `include/pins_config.h` |
| **Static IPv4** | `192.168.1.34` (GW/DNS `192.168.1.1`, `/24`) | Matches Verizon CR1000A permanent lease; auto-falls back to DHCP at `2.5 s` |
| **OptiPlex Endpoints** | `http://192.168.1.152:8766/api/clicker/trigger`<br>`http://192.168.1.152:8766/api/clicker/telemetry` | Active heartbeat every `300 s` (`TELEMETRY_HEARTBEAT_MS`); does not reset idle sleep timer |
| **Firmware Revision** | **`Rev v3.4.7`** | Source: `hardware/armory_strap_button/PlatformIO/` |
| **Mechanical CAD** | **`v3.13`** (`armoryclicker_v313_base.step` + `armoryclicker_v313_lid_d2_down_out.step` / `armoryclicker_v313_lid_single.step`) | `48.80 × 38.60 × 10.70 mm` pod (`66.90 mm` flush strap-wing span), `-Y` USB-C Clamshell Spine, `MK1` `45°` corner snorkel + optional `D2` `28.5°` outboard cancel tunnel (`40.0 mm` baseline) |

---

## 2. Hardware BOM, GPIO Pinout & Power Architecture

| Component / Signal | Pin / Spec | Function & Deep-Sleep Handling |
|---|---|---|
| **MCU** | **Seeed Studio XIAO ESP32-C6** | `80 MHz` idle CPU (`setCpuFrequencyMhz(80)`), boosted to `160 MHz` during voice capture; ceramic antenna (`GPIO3=LOW`, `GPIO14=LOW`; turned off before sleep) |
| **Battery** | `LP502030` `3.7 V` `250 mAh` LiPo w/ PCM | Charged via USB-C (`100 mA`). Estimated model fallback: `22 mA` active |
| **Battery ADC (`A0`)** | `GPIO0` (`PIN_BATT_ADC`) via `2 × 220 kΩ` divider | `BATT_ADC_CAL = 1.026f`; `1 ms` + `250 µs` inter-sample settle (16× avg). Isolated via `rtc_gpio_isolate(GPIO0)` in deep sleep |
| **Tactile Switch (`SW1`)** | `D1 / GPIO1` (`PIN_BTN1`, active LOW) | `INPUT_PULLUP`; LP-GPIO deep-sleep wake (`ESP_GPIO_WAKEUP_GPIO_LOW`) |
| **User LED** | `GPIO15` (`PIN_LED`, active LOW) | ESP32-C6 strapping pin — initialized post-rescue; reset before sleep |
| **I2S MEMS Mic (`MK1`)** | **INMP441** bottom-port round PCB (`Ø14.0 mm`), `L/R → GND` | Left-channel mono (`16 kHz`). `PIN_MIC_SCK = D2/GPIO2`, `PIN_MIC_WS = D3/GPIO21`, `PIN_MIC_SD = D4/GPIO22`, `PIN_MIC_PWR = D5/GPIO23` (`40 mA` drive). Per `DS-INMP441` Table 1, stopping `SCK` with `CHIPEN=HIGH` (6-pin breakouts wired to always-on `3V3`) yields **`0.80 mA` Standby** (`~7–8%/day` leak); wiring `MK1/MK2` `VDD` to `D5 / GPIO23` cuts sleep draw to **`0 µA`** (`~24 µA` total pod sleep). On ESP32-C6 deep sleep, keep `ESP_PD_DOMAIN_VDDSDIO` on `AUTO` (`ON`) to avoid sleep-entry `PANIC` |

### Power & Sleep Management
- **Idle Wi-Fi mode:** `WIFI_PS_MIN_MODEM` (`~22 mA` average active draw while keeping HTTP `/api/*` and OTA responsive).
- **Voice capture boost:** Temporarily switches to `160 MHz` CPU + `WIFI_PS_NONE` only during the `~2–5 s` voice capture (`~0.05 mAh` extra per voice command) and immediately restores `80 MHz` + `WIFI_PS_MIN_MODEM` when `/api/mic/record` finishes (or after a `6.5 s` failsafe).
- **Idle timeout & auto-sleep:** Default `30 min` (`DEFAULT_SLEEP_MIN = 30`), synced automatically from OptiPlex (`desiredSleepMin`), plus immediate deep-sleep trigger on workout finish or voice command (`"sleep clicker"`).
- **Offline self-sleep:** If unplugged and Wi-Fi is lost for `90 s`, enters deep sleep instead of reboot-looping.

---

## 3. Mechanical & Acoustic Enclosure (`v3.11` / `A2` 45° Corner Snorkel)

### Physical Acoustic Path (`build_armory_strap_button_cad.py`)
- **Orientation:** Wear button-down (`A2` `-Y` side UP toward chin) on the Polar chest strap so the `45°` corner snorkel aims **up and out toward the mouth** (~15–20 cm distance), clear of under-pec skin folds and sweat drip.
- **Mic Pocket & Seal Ring:** `Ø14.40 mm` cup (`cup_z0 = 7.50 mm`, `1.45 mm` skirt, `+X/+Y` open wire exit) around a flat `Ø6.0 / Ø3.0 mm` seal ring (`seal_z0 = 8.20 mm`). Stretched single-layer PTFE tape covers the port against sweat/chalk.
- **Port Plenum & Corner Tunnel:** `Ø3.0 mm × 1.80 mm` plenum transitions at `90°` into a support-free `3.20 × 1.45 mm` (`3.43 mm²`, `d_eq ≈ 2.09 mm`) `45°` gable tunnel exiting `15.60 mm` away at the `-X/-Y` soap-bar corner.

### Acoustic Physics & Measured Spectrum
- **Quarter-wave pipe resonance:** `L_eff ≈ 17.1 mm` → `f_1/4 ≈ 5.0 kHz` (above the `300–3400 Hz` vocal core).
- **Helmholtz plenum+duct resonance:** `≈ 6.85 kHz`.
- **Viscous boundary layer (`δ_v`):** `0.069 mm` @ `1 kHz`, `0.040 mm` @ `3 kHz` (negligible loss inside `d_eq = 2.09 mm`).
- **Measured `a2_new_quiet` 4-station spectral distribution (`> 130 Hz`):**
  - `130–300 Hz`: `17.2%` | `300–600 Hz`: `28.3%` | `600–1200 Hz`: `37.3%` | `1200–2400 Hz`: `14.1%` | `2400–4000 Hz`: `1.6%` | `4000–5500 Hz`: `0.8%` | `5500–7500 Hz`: `0.6%`
  - **Key takeaway:** Smooth natural vocal roll-off with **zero `5 kHz` resonant spike**, and **3×–4× more `4.0–7.5 kHz` consonant energy** than the superseded `B2` flat-face lid (`0.2%` @ `4–5.5 kHz`, `0.2%` @ `5.5–7.5 kHz`).

### Hardware Rework Verdict (Don't Chase Diminishing Returns)
| Potential Hardware Change | Estimated Command Accuracy Gain | Verdict |
|---|---:|---|
| **Silicone/foam perimeter gasket around `Ø3–Ø6 mm` brass port ring** (if ever opening the lid) | **~1–2%** | Good assembly hygiene if rebuilding/opening (prevents mic drift & damps `SW1` release thump; keep glue/silicone clear of the `Ø1 mm` center hole); **not** worth tearing open a working pod alone |
| **Reworking tunnel length/diameter for different resonance** | **~0–1%** | **Do not do.** Existing `5.0 kHz` / `6.85 kHz` resonances sit cleanly above the `300–3400 Hz` speech core |
| **Swapping `INMP441` for a higher-SNR single MEMS (`69–73 dB` SNR)** | **~0–1%** | **Do not do.** Gym chest capture is 100% ambient-noise-limited (speakers, breathing, shirt rub), never mic self-noise-limited (`INMP441` is `61 dB` SNR, `120 dB SPL AOP`) |
| **Dual-mic stereo I2S endfire array** (2nd `INMP441` w/ `L/R → 3V3`, `~18 mm` chin-axis spacing) | **+5–10% in extreme un-ducked music** | Only hardware change capable of real physical room rejection (`+6–10 dB` far-field null); **unnecessary** while Denon ducking + `A2` snorkel already hit `100%` |

---

## 4. Firmware Audio & Gesture Pipeline (`Rev v3.4.7`)

### Gesture State Machine (`include/button_engine.h`, `ONE_BUTTON` default)
- `DEBOUNCE_MS = 15` | `MULTI_TAP_WINDOW_MS = 280` | `LONG_PRESS_MS = 300`
- **1× Tap:** `check` (Log current planned set + start rest timer)
- **2× Tap:** `record` (Arm/stop DVR camera clip)
- **3× Tap:** `undo` (Uncheck last set)
- **Hold (`≥ 300 ms`):** `voice` (Push-to-talk remote mic capture)
- Deep-sleep wake presses dispatch directly through `dispatchWakePress()` so waking directly into a hold or multi-tap works without dropping the first press.

### I2S Capture, FreeRTOS Ring Buffer & DSP (`include/mic_i2s.h`)
- **I2S format:** `I2S_NUM_0` Master RX, `16,000 Hz`, Philips standard `32-bit` slots (`I2S_SLOT_MODE_MONO`, `I2S_STD_SLOT_LEFT`), **`8` DMA descriptors × `256` frames (`128 ms`)**.
- **2.048 s FreeRTOS SRAM Ring Buffer (`Rev v3.4.7`):** Decouples I2S reads from TCP/Wi-Fi writes via a dedicated FreeRTOS task (`mic_ring`, priority `configMAX_PRIORITIES - 3`) feeding a **`64 KB` (`32,768` `int16_t` samples = `2.048 s` @ `16 kHz`)** power-of-2 ring buffer (`portMUX_TYPE` critical section). Prevents mid-sentence audio dropouts during Wi-Fi/TCP stalls up to `~2 s` in weak-RSSI corners (e.g., Smith Machine `-71 dBm`).
- **24-bit precision (`Rev v3.2.5`):** `x = static_cast<float>(raw32 >> 8) * (1.0f / 256.0f)` retains full 24-bit `INMP441` resolution (`[31:8]`) before the DC blocker and digital gain.
- **1-pole DC blocker:** `y = x - hpX + 0.992f * hpY` (`~20 Hz` corner).
- **Digital gain & soft limiter:** `DEFAULT_MIC_GAIN = 8` (`+18 dB`) with smooth `tanh` soft-knee above `26000` (ceiling `32767`). Across all `36` real field-test WAVs (`Quiet`, `Vol 60`, `Vol 70`), `8x` triggered the soft limiter on only **`0.00%–0.01%`** of samples with peaks at **`-0.3` to `-11.1 dBFS`**.

### Zero-Dead-Time Voice Sequence (`Rev v3.4.7` in `src/main.cpp` + `mic_i2s.h`)
1. At **`180 ms`** of button hold (`buttons.activeHoldMs(now) >= 180`), `loop()` calls `mic.prewarm()` and pumps DMA buffers non-blockingly (`mic.pumpWarmup()`), finishing the `100 ms` `INMP441` wake & DC settle **before** the `300 ms` hold triggers.
2. At **`300 ms`** (`onButtonAction("voice")`), firmware engages `setVoiceWifiBoost(true)` (`160 MHz` CPU + `WIFI_PS_NONE`, LED stays off), calls `mic.startRingCapture(gMicGain)` **before** the HTTP `POST` so speech during the `91–188 ms` `POST` + TCP turnaround is captured into RAM, skips blocking `blinkLed()`, and `POST`s to OptiPlex.
3. OptiPlex immediately returns `200 OK` (`duckAsync: True`) and pulls `GET /api/mic/record?sec=5&gain=8`.
4. `streamWav()` preserves up to **`350 ms` (`5,600` samples)** of pre-roll already in the ring (eliminating first-word clipping such as `"160"` → `"60"`), sets `client.setNoDelay(true)`, transmits PCM via a retrying `writeAll()` loop (`1,500 ms` stall timeout; never drops partial TCP writes), restores `80 MHz` + `WIFI_PS_MIN_MODEM` on exit, and logs `drop=%u` in `diag_log` (verified `3.000 s` WAV, `drop=0`).

### Clicker HTTP Endpoints (`src/main.cpp`)
| Method & Path | Purpose |
|---|---|
| `GET /` | Dark-mode dashboard, gesture trainer (`75 ms` poll), live mic VU/waveform/record test (`include/web_ui.h`) |
| `GET /api/status` | Telemetry JSON (`rev`, `batt_pct`, `batt_v`, `rssi`, `mic_ready`, `mic_gain`, `diag_log`, `samples`) |
| `GET /api/event` | Latest gesture event for silent trainer |
| `POST /api/config` | Persists `mode`, `multi_tap_ms`, `long_press_ms`, `sleep_min` (`2..60`), `mic_gain` (`2..12`) in NVS; OptiPlex `#clicker` pushes `long_press_ms`, `multi_tap_ms`, and `sleep_min` here live or on next wake |
| `POST /api/train` / `POST /api/test` | Silent trainer toggle/clear / manual trigger test |
| `POST /api/batt-reset` / `POST /api/reboot` / `POST /api/sleep` | Reset awake counter / restart / immediate deep sleep |
| `GET /api/mic/level` | `40 ms` RMS/peak/non-zero diagnostic probe |
| `GET /api/mic/record?sec=N&gain=G` | Streams `16 kHz` mono 16-bit PCM WAV (`1..6 s`) |
| `POST /update` | Browser / `curl` `.bin` OTA firmware update |

---

## 5. OptiPlex Server Pipeline (`server/armory_cam/`)

1. **Async Trigger, Odd-Byte Alignment & Ducking (`RoomVoiceService.trigger_remote_mic_wake`, `room_voice.py`):**
   - Immediately updates armed UI state and spawns `_arm_side_effects()` (proportional Denon duck `-4.5` to `-8.0 dB` + `120 ms` ready chime) off the HTTP request thread so `POST /api/clicker/trigger` returns `200 OK` (`{"ok": true, "mode": "remote_mic", "duckAsync": true}`) in `< 10 ms`.
   - Carries leftover odd bytes across `resp.read(2048)` TCP reads so `int16` sample alignment is never corrupted on uneven packet boundaries.
   - If the HTTP WAV pull fails or returns `< 0.25 s`, automatically falls back to `PowerConf S330` (`trigger_manual_wake(chime=False)`).
2. **Streaming VAD & Tail Crop (`_vad_cut_remote_pcm`):**
   - Causal 4th-order `130 Hz` Butterworth HPF → `SileroStreamingVad` (`prob >= 0.42`, `rms >= 0.0025`, `0.25 s` initial transient guard, `3` consecutive onset frames, `+3.5 dB` music floor gate when `floor_db > -42 dB`).
   - `no_speech_timeout_sec = 2.8 s`, `silence_stop_sec = 0.80 s`, `min_speech_sec = 0.32 s`, `max_sec = 4.5 s`.
   - Crops trailing non-speech music tail cleanly at `last_speech_sample + 0.22 s` so bare music never reaches Whisper.
3. **Pre-ASR Conditioning (`prepare_remote_mic_audio`):**
   - Zero-phase 4th-order `130 Hz` Butterworth (`sosfiltfilt`) → `160 ms` frame P85 active-RMS leveling (`target = 0.14`, max `12x` gain) → `tanh(hp * gain * 1.15) * 0.90`.
4. **Focused Prompt & Decode (`build_remote_mic_prompt` + `_transcribe_utterance`):**
   - Strips TV/guest/wallboard names (`SmartSpin`, `Matt`, `Ryder`, `Jared`, `Mark`, etc.) and seeds lifting & set-correction grammar (`"Last set was 160 for 10. 2B set 1 12 reps."`) + active `biasPhrases`.
   - `faster-whisper` `small.en` (`cuda/int8_float16`, `beam_size=1`, `temperature=0.0`, `max_new_tokens=36`, `~640 ms/clip` on GTX 1650).
   - `src/lifts/voiceParser.ts` handles phonetic recovery (`vlog → log`, `log to 25 → log 225`, leading `for 10`, `rpe`, etc.) plus targeted `amend_set` (`"2B set 1 12 reps"`, `"Smith Machine Row set 1 was 160 for 12"`, `"set 1 was 280 for 6"` without moving the active cursor).
5. **Diagnostics & Rolling Clip Ring:**
   - `S:\ArmoryCam\clicker_clips\`: Rolling ring of the **20 most recent raw Clicker WAV + JSON clips** (`_save_remote_mic_debug_clip()`).
   - `S:\ArmoryCam\logs\voice_events.jsonl`, `S:\ArmoryCam\logs\clicker_battery.jsonl`, `S:\ArmoryCam\clicker_state.json`.

---

## 6. Empirical Benchmark Archive & "DO NOT RE-LITIGATE" Decision Ledger

> **What the saved `field_test/*_clicker.wav` files actually are:**
> All `36` WAVs in `scratch\field_test\` (`a2_*`, `a2_new_*`, `b2_*`) were pulled raw from `http://192.168.1.34/api/mic/record?sec=5&gain=8` (**0% server DSP applied**; recorded on `Rev v3.2.0` firmware prior to `Rev v3.2.5`'s 24-bit precision & hold pre-warm upgrades). The `hurricane_samples` clips mixed `a2_quiet` with real Denon Vol 70 room recordings at `+3, 0, -3, -6 dB` SNR.

### Settled Benchmarks (2026-11-29 Hurricane Lab + 2026-12-03 Full 36-Clip Re-Check)

| Decision Area | Winner (Production) | Alternatives Tested & Measured Results | Verdict |
|---|---|---|---|
| **Enclosure Acoustic Port** | **`A2` 45° Corner Snorkel** | `A2` (`a2_*` + `a2_new_*`): **`24/24` (100%)** across Quiet, Vol 60, Vol 70<br>`B2` flat face (`b2_*`): **`9/12`** (3 misses in Vol 60/70; 3–4× less `4–7.5 kHz` air) | **LOCKED** (`A2` wins by wide margin) |
| **Pre-ASR DSP Filter** | **`prepare_remote_mic_audio`** (`130 Hz` 4th-ord HPF + P85 RMS + `tanh`) | `hpf130_rms`: **`22/24`** real, **`16/16` Hurricane** (`WER 0.009`), **`24/24` `A2`**, `0` loops<br>`prod_85hz_pk`: `9/16` Hurricane (`WER 1.866`, hallucination loops)<br>`bp140_3800`: hurt `4–8 kHz` sibilants (`9/16` vs `13/16` phon)<br>`hpf130_presence` (`+3.5 dB @ 2.2 kHz`): `15/16` vs `16/16` Hurricane<br>`hpf150` / `2.6 kHz` boost / linear soft-knee (`2026-12-03`): identical `33/36`, zero improvement<br>`noisereduce`: `8/16` (`103.7 ms`) · `RNNoise`: `5/16` (`680.8 ms`) | **LOCKED** (`hpf130_rms` dominates) |
| **Whisper Model & Beam** | **`small.en` (`cuda/int8_float16`, `beam_size=1`)** | `small.en beam=1`: **`22/24` + `16/16` Hurricane** in `640 ms`<br>`small.en beam=2/3` (`2026-12-03`): same `33/36`, slower (`683–701 ms`)<br>`small.en beam=5`: `9/16` Hurricane (extra prompt loops)<br>`medium.en`: `15/16` Hurricane, `2.4×` slower (`1565 ms`)<br>`distil-large-v3`: `5/16` Hurricane (`3.56 GB` VRAM, weaker prompt adherence) | **LOCKED** (`small.en beam=1`) |
| **Prompting Strategy** | **`build_remote_mic_prompt`** (lifting grammar, zero TV/guest names) | Stripping TV/guest names (`"Matt"`, `"Ryder"`, `"Mark"`, `"SmartSpin"`) & leading with set numbers jumped Hurricane **`9/16 → 16/16`** | **LOCKED** |
| **Live Line-In AEC on Clicker** | **Disabled** | Post-hoc GCC-PHAT ref subtraction across 16 music clips: **`12/16` exact** (same as `hpf130_rms` alone), `mean \|corr\| = 0.076` due to chest proximity + clock drift | **LOCKED** (Keep off) |
| **Firmware Mic Gain** | **`DEFAULT_MIC_GAIN = 8` (`+18 dB`)** | Measured across 36 real WAVs: peaks `-0.3` to `-11.1 dBFS`, **`0.00%–0.01%`** soft-limiter hits | **LOCKED** |
| **Live Gym Record** | **Production Nov 30 – Dec 1** | **`14 / 14` (100%)** remote clicker commands (`Undo`, `Cancel`, `225 for 10`, `Replay last clip`, `130 for 12`, `140 for 12`, `120 for 15`, `For 17`, `Close the gym`), zero fallbacks, Music up to `-26.9 dB` Line-In | Verified |

---

## 7. Build, OTA Flash & 4-Position Field Test Runbook

### Build & OTA Flash (`Rev v3.2.5`)
```powershell
# 1. Compile firmware
& "$env:USERPROFILE\.platformio\penv\Scripts\pio.exe" run -d "hardware\armory_strap_button\PlatformIO"

# 2. Wake clicker (single tap) so 192.168.1.34 is reachable, verify current rev
curl.exe -s http://192.168.1.34/api/status

# 3. Upload compiled firmware over HTTP OTA (reboot takes ~3s)
curl.exe -F "update=@hardware\armory_strap_button\PlatformIO\.pio\build\seeed_xiao_esp32c6\firmware.bin" http://192.168.1.34/update

# 4. Verify new rev & mic health
curl.exe -s http://192.168.1.34/api/status
curl.exe -s http://192.168.1.34/api/mic/level
```

### 4-Position Guided Benchmark (`Smith`, `Rack`, `Facing`, `Fly` @ `Quiet / Vol 60 / Vol 70`)
- Harness location: `C:\Users\davef\.gemini\antigravity\brain\56cb6b62-18d8-4348-a2a7-c3fc7b3057b1\scratch\field_test\run_ab_suite.py`
- Run live:
  ```powershell
  python "C:\Users\davef\.gemini\antigravity\brain\56cb6b62-18d8-4348-a2a7-c3fc7b3057b1\scratch\field_test\run_ab_suite.py" --lid a2_new --cond all --gain 8
  ```
- **When is it actually worth re-running?** Only after a **firmware audio capture change** (such as validating `Rev v3.2.5` 24-bit + pre-warm on a live workout) or a **physical enclosure/mic rebuild**. Do **not** re-run just to tweak Whisper beam/model or server HPF/denoiser settings—those are already settled in Section 6.

---

## 8. Pure ESP-NOW 3-Mode Stack (`Rev v3.4.0` + `ArmoryEspNowRx` v1.1.0)

Pure ESP-NOW replaces router Wi-Fi during workouts with direct Channel `11` peer-to-peer packets between the clicker and a spare XIAO ESP32-C6 USB dongle (`hardware/armory_espnow_rx/PlatformIO/`), streaming `16 kHz` voice as stateless `4:1` IMA-ADPCM packets (`248` bytes each, `~29.56 ms` / packet, verified **`24/24 = 100%`** on `A2`/`A2_new` with `26.8 dB` median SNR).

### 3 Operating Modes (Switchable Live from Armory Console `#clicker` / `POST /api/espnow/mode`)
1. **`wifi` — Wi-Fi (Router / Web UI):** Full HTTP Web UI + ArduinoOTA at `192.168.1.34`.
2. **`espnow_ptt` — ESP-NOW Push-to-Talk (Max Battery):** Sleeps `5 s` after idle (`150 ms` wake-to-ACK), streams IMA-ADPCM (`stream_id = 1..60000`) on `Hold Voice` with live Silero VAD `ACK_STOP_AUDIO`.
3. **`espnow_hot` — ESP-NOW Always-Hot Mic (Live Voice):** Requires paired RX MAC (`hasRxMac()`). Streams continuous non-blocking `16 kHz` IMA-ADPCM (`ESPNOW_HOT_STREAM_ID = 0xFFFE`) directly into `RoomVoiceService.feed_hot_mic_pcm()` (110 Hz causal HPF -> `openWakeWord` + Silero VAD + `remote_mic=True` GPU Whisper ASR; automatically mutes S330 room-mic trigger competition while live while preserving 24/7 S330 audio backup). Button gestures (`1×`/`2×`/`3×`/PTT `Hold`) remain active in parallel; 5-minute `ACT_HEARTBEAT` + `ACT_SLEEP` keep `clicker_battery.jsonl` accurate.

### Key Files
- Shared protocol + IMA-ADPCM encoder: `hardware/armory_strap_button/PlatformIO/include/espnow_proto.h` & `hardware/armory_espnow_rx/PlatformIO/include/espnow_proto.h` (identical)
- USB Receiver Dongle (`v1.1.0`, `921600` baud): `hardware/armory_espnow_rx/PlatformIO/src/main.cpp` (non-ISR `xQueueSend`, non-blocking CDC TX, 2s OTA/sleep retry grace, async `ACK_SET_MODE`/`ACK_ENTER_WIFI_OTA`/`ACK_SLEEP_NOW`)
- Clicker Firmware (`Rev v3.4.0`): `hardware/armory_strap_button/PlatformIO/` (`espnow_link.h`, `mic_i2s.h`, `button_engine.h`, `main.cpp`, `web_ui.h`)
- OptiPlex Serial Bridge & Voice: `server/armory_cam/espnow_bridge.py` + `RoomVoiceService.trigger_remote_mic_stream()` + `RoomVoiceService.feed_hot_mic_pcm()`
- Server endpoints & UI: `#clicker` tab (`key 8`), `GET /api/espnow/status`, `POST /api/espnow/mode`, `POST /api/espnow/queue-ota`

### Activation Checklist
1. **Flash USB Receiver (`ArmoryEspNowRx` v1.1.0):** Plug spare XIAO ESP32-C6 into OptiPlex USB (short extension recommended), run `pio run -d hardware/armory_espnow_rx/PlatformIO -t upload`. `EspNowBridge` auto-discovers it (`#clicker` -> **DONGLE ONLINE**).
2. **OTA-Flash Clicker (`Rev v3.4.7`):** Single-tap clicker awake (`192.168.1.34`), upload `hardware/armory_strap_button/PlatformIO/.pio/build/seeed_xiao_esp32c6/firmware.bin` to `http://192.168.1.34/update`.
3. **Switch Mode (`espnow_ptt` / `espnow_hot`):** Pick your mode in Armory Console `#clicker` -> **Apply Mode** (server refuses to push non-Wi-Fi over HTTP unless the dongle is already online).
4. **Future OTA/Web UI Access:** Plugging in USB-C, clicking **Queue Wi-Fi OTA on Next Click** (`POST /api/espnow/queue-ota`), switching Mode -> `Wi-Fi`, or holding `SW1` for `≥ 1.5 s` across paperclip `RESET` brings the clicker back onto Wi-Fi.

### RF Channel Hygiene & 2.4 GHz Coexistence (CRITICAL)
- **Router / Camera Channel (`Ch 1`) vs ESP-NOW (`Ch 11`):** Dave's Archer 2.4 GHz Wi-Fi and both Thingino RTSP cameras (`Armory-Rack`, `Armory-Smith`, `~6 Mbps` CBR each = `~12 Mbps` total) operate on **Channel `1`**. `ESPNOW_CHANNEL = 11` (`espnow_proto.h`) is intentionally placed on a **non-overlapping `2.4 GHz` channel** clear of the camera streams — **do not move ESP-NOW onto Channel `1`**. If the router's `2.4 GHz` channel is ever changed, keep ESP-NOW on a non-overlapping channel from `{1, 6, 11}`.
- **Never Allow Duplicate Camera FFmpeg Streams:** On `2026-12-11`, a pause/resume race spawned `4` concurrent `ffmpeg.exe` RTSP processes (`2` per camera = `~24 Mbps` on Ch `1`), starving Wi-Fi TCP writes in the Smith Machine corner (`-71 dBm`). Fixed permanently in `armory_cam_server.py` via `_rtsp_gen` / `_backup_gen` generation ownership and stale-process kill guards; verify `ffmpeg.exe` count stays `<= 2`.
- **Wi-Fi vs ESP-NOW Transport Tradeoff:**
  - **`wifi` (`256 kbps` + `2.048 s` ring buffer):** With only `2` camera streams and `Rev v3.4.7`'s `64 KB` ring buffer, transient Wi-Fi stalls up to `~2 s` add at most slight latency with `0` dropped audio.
  - **`espnow_ptt` (`~64 kbps` `4:1` IMA-ADPCM):** Eliminates router/TCP handshake for faster deep-sleep wake and lower click-to-ack latency, but uses stateless `~29.56 ms` frames without a multi-second TCP retransmit window — keeping `ESPNOW_CHANNEL = 11` clear of Ch `1` cameras is essential so RF bursts don't drop frames.
