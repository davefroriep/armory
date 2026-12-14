# ArmoryClicker — Subsystem Truth Card

## Active Reality
- **Pod:** `ArmoryClicker` (`Rev v3.4.10`, CAD `v3.13` `-Y` USB-C Spine: Base + `D2` Down & Out Dual-Mic + Single-Mic Lids; Pod #1 Single-Mic `192.168.1.34` / `armoryclicker.local`; Pod #2 `D2` Dual-Mic `MAC 58:E6:C5:19:A1:EC` → `192.168.1.35` / `armoryclicker2.local`), Seeed XIAO ESP32-C6, `LP502030` `250 mAh` LiPo (`A0/GPIO0` `2×220 kΩ`), `SW1` (`D1/GPIO1`), `INMP441` I2S mic (`D2=SCK`, `D3=WS`, `D4=SD`, `D5/GPIO23=mic VDD power gate`).
- **Modes & Sync:** 3-mode stack in `hardware/armory_strap_button/PlatformIO/` (Wi-Fi `:8766/api/clicker/trigger` w/ Pod #2 `ch=2` streaming `MK1` live + automatic `MK2` NLMS Pass-2 rescue + saving 2-ch WAVs to `clicker_clips/`, Pure ESP-NOW PTT via `hardware/armory_espnow_rx/`, Always-Hot Mic); two-way NVS config sync + auto-OTA on `boot`/`heartbeat` when pod `rev != FW_REVISION` from OptiPlex `#clicker` (`long_press_ms=300`, `multi_tap_ms=280`, `sleep_min=30`).
- **Best-of-Every-Mic Voice Arbiter (`D017`, `voice_arbiter.py` + `vocal_ai.py` + `room_voice.py::_arbitrate_remote`):** Clicker PTT = staged ladder, stop at first *confident* stage → (1) `MK1` solo (valid command **and** Whisper `avg_logprob ≥ −0.68` → done, ~600 ms, zero extra hops) → (2) `NLMS(MK1,MK2)` + `Kim_Vocal_2(MK1)` (GPU ~0.5 s, starts only when needed) → PowerConf post-AEC slice (10 s ring `_pc_ring`, saved as `<clip>_pc.wav`) as 3rd opinion → (3) `Kim(MK1)+Kim(MK2)→NLMS`. Independent agreement wins; `NLMS` alone is never trusted; bare/stuttered numbers (`"320."`, `"320. 320."`) and echo repeats (`"Yeah. Yeah."`) never count as commands; no confident answer → `"Didn't catch that"`. Hey Jarvis (S330): empty / `lp < −0.80` / bare number → Kim strips leftover music and re-decodes (adopted only if clearly better). Model `S:\ArmoryCam\models\Kim_Vocal_2.onnx` (not in git, see DR master). Per-clip trace (`arb_stage`, `arb_reason`, `arb_trace`) lands in `clicker_clips/*.json`. Real 25-clip replay: `23/23` correct (MK1-only `17/23`).
- **Voice Flow:** `180 ms` pre-warm → `300 ms` hold → 2.048 s FreeRTOS SRAM ring buffer (350 ms pre-roll) + `160 MHz` Wi-Fi boost + async Denon duck/chime + 3-attempt HTTP pull → `16 kHz` 24-bit I2S → Silero VAD (`0.25s` transient guard, `0.80s` silence stop, `-42 dB` music gate) + `faster-whisper small.en` CUDA → ElevenLabs Brian `v4`.
- **Deep Refs:** `docs/ARMORY_CLICKER_MASTER_REFERENCE.md` and `hardware/armory_strap_button/armory_strap_button_spec.md`.

## Locked Preferences & Invariants
- **Speech-recognition choices are SETTLED — search before proposing any swap:** `python scripts/catalog.py search whisper` (or `asr`, `dsp`, `kim`, `nlms`). Live first pass = Whisper `small.en` beam 1 (`D018`); `medium.en` tried & rejected live (2.4× slower, not better — `D019`); `distil-large-v3`, beam 2/3/5, other pre-ASR filters, clicker Line-In AEC, GTCRN/spectral denoisers all rejected (`D020`–`D025`). **Untested so far:** Moonshine, Parakeet, Vosk/sherpa command-grammar ASR.
- Hold threshold is **`300 ms`** (`400–500 ms` feels sluggish).
- Deep-sleep drain must be **`<0.3%/day`** (`~24 µA` via `D5/GPIO23` mic power gate; `0.80 mA` / `~7.9%/day` always-on mic leak is unacceptable).
- Keep `ESP_PD_DOMAIN_VDDSDIO` on `AUTO` (`ON`) on ESP32-C6 to prevent deep-sleep `PANIC`.
- Call `rtc_gpio_hold_dis(PIN_RF_SW_PWR)` + `gpio_hold_dis(PIN_RF_SW_PWR)` on wake because `rtc_gpio_isolate()` enables pad hold and leaves the XIAO ESP32-C6 RF switch unpowered after deep sleep.
- CAD strap wings use a single straight `10.2°` ramp (no S-curve, no nubs) + full `360°` mic pockets (`+0.25 mm` walls).

## Dead Ends / Retired — DO NOT RESURRECT
- Legacy Bluetooth HID button (`bt_button.py` + `/api/bt-button/*`) is physically gone & deleted (`cb71b82`).
- Do not rework `A2` snorkel resonance or swap `INMP441` for a higher-SNR single mic (capture is ambient-noise-limited).
- Legacy `1-button/2-button` dropdown and PICO keepalive UI are retired (`5e8dcde`).
