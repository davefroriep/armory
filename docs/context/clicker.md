# ArmoryClicker — Subsystem Truth Card

## Active Reality
- **Pod:** `ArmoryClicker` (`FW Rev v3.4.10`, CAD **`v4.0`** 2-Part Front-Housing-First `48.80×38.60×11.10 mm`, `66.90 mm` wings, `armoryclicker_v4_front_d2.step` + `armoryclicker_v4_backplate.step`; archived `vX` JLCPCB single-board concept in `hardware/armory_strap_button/sandbox_v4/`; active Pod #1 Single-Mic `192.168.1.34` / `armoryclicker.local`; Pod #2 `D2` Dual-Mic `MAC 58:E6:C5:19:A1:EC` → `192.168.1.35` / `armoryclicker2.local`), Seeed XIAO ESP32-C6, `LP502030` `250 mAh` LiPo (`A0/GPIO0` `2×220 kΩ`), `SW1` (`D1/GPIO1`), `INMP441` I2S mic (`D2=SCK`, `D3=WS`, `D4=SD`, `D5/GPIO23=mic VDD power gate`), `10×3.4 mm` (`1034`) chest haptic (`D10/GPIO18` via `330 Ω` + `2N2222A` + `1N4148`), front `0.40 mm` `CHG1`/`D4` windows, 1-piece `-Y` USB-C, barb-free `0.12 mm` CA-glued seam.
- **Modes & Sync:** 3-mode stack in `hardware/armory_strap_button/PlatformIO/` (Wi-Fi `:8766/api/clicker/trigger` w/ Pod #2 `ch=2` streaming `MK1` live + Dual-Brain arbiter + 80-clip 2-ch/PowerConf `_pc.wav` ring in `clicker_clips/` + nightly 2 AM shadow comparison in `nightly_asr_shadow.py`, Pure ESP-NOW PTT via `hardware/armory_espnow_rx/`, Always-Hot Mic); two-way NVS config sync + auto-OTA on `boot`/`heartbeat` when pod `rev != FW_REVISION` from OptiPlex `#clicker` (`long_press_ms=300`, `multi_tap_ms=280`, `sleep_min=30`).
- **Dual-Brain Voice Arbiter (`D027`, `parakeet_asr.py` + `voice_arbiter.py` + `vocal_ai.py` + `room_voice.py`):** Clicker PTT & PowerConf `"Hey Jarvis"` run Stage-1 **parallel** `base.en` (GPU `216 ms`, `+136 MiB`) + **NVIDIA Parakeet TDT v2 INT8** (CPU `368 ms`, `+8 MiB` VRAM) -> stop on cross-arch agreement or Parakeet rescue -> escalate only on conflict/miss to `small.en` -> `NLMS(MK1,MK2)` + `Kim_Vocal_2(MK1)` -> PowerConf post-AEC ring (`_pc.wav`) -> `Kim(MK1)+Kim(MK2)->NLMS`. Active workout exercises + `activeSet` (`weight/reps`) prioritize ahead of generic prompts (`[:80]` cap) to break ties; silence hallucinations gated (`SilFA=0/4`, `lp < -1.05`). 40-clip replay: **`16/16` Easy (`518 ms` avg), `7/7` Loud (`6/7` in Stage 1), `0/4` Silence FA, `13/13` Workout**.
- **Voice Flow:** `180 ms` pre-warm → `300 ms` hold → 2.048 s FreeRTOS SRAM ring buffer (350 ms pre-roll) + `160 MHz` Wi-Fi boost + async Denon duck/chime + 3-attempt HTTP pull → `16 kHz` 24-bit I2S → Silero VAD (`0.25s` transient guard, `0.50s` silence stop [`-300 ms`], `-42 dB` music gate) → Dual-Brain ASR → ElevenLabs Brian `v4`.
- **Deep Refs:** `docs/ARMORY_CLICKER_MASTER_REFERENCE.md` and `hardware/armory_strap_button/armory_strap_button_spec.md`.

## Locked Preferences & Invariants
- **Speech-recognition choices are SETTLED — search before proposing any swap:** `python scripts/catalog.py search whisper` (or `asr`, `parakeet`, `kim`, `nlms`). Dual-Brain Stage-1 = `base.en` GPU + `Parakeet TDT v2` CPU (`D027`); `small.en` beam 1 (`D018`) & `Kim_Vocal_2` (`D017`) for Stage-2/3; `medium.en`, `distil-large-v3`, `Moonshine`, `Vosk`, `Parakeet v3/CTC`, `tiny.en+Para`, single-pass stereo `Kim`, beam 2/3/5, clicker AEC all rejected (`D019`–`D028`).
- Hold threshold is **`300 ms`** (`400–500 ms` feels sluggish).
- Deep-sleep drain must be **`<0.3%/day`** (`~24 µA` via `D5/GPIO23` mic power gate; `0.80 mA` / `~7.9%/day` always-on mic leak is unacceptable).
- Keep `ESP_PD_DOMAIN_VDDSDIO` on `AUTO` (`ON`) on ESP32-C6 to prevent deep-sleep `PANIC`.
- Call `rtc_gpio_hold_dis(PIN_RF_SW_PWR)` + `gpio_hold_dis(PIN_RF_SW_PWR)` on wake because `rtc_gpio_isolate()` enables pad hold and leaves the XIAO ESP32-C6 RF switch unpowered after deep sleep.
- CAD strap wings use a single straight `10.2°` ramp (no S-curve, no nubs) + full `360°` mic pockets (`+0.25 mm` walls).

## Dead Ends / Retired — DO NOT RESURRECT
- Legacy Bluetooth HID button (`bt_button.py` + `/api/bt-button/*`) is physically gone & deleted (`cb71b82`).
- Do not rework `A2` snorkel resonance or swap `INMP441` for a higher-SNR single mic (capture is ambient-noise-limited).
- Legacy `1-button/2-button` dropdown and PICO keepalive UI are retired (`5e8dcde`).
