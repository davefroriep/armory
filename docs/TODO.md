# Armory Fit — Engineering & Training Roadmap (`TODO`)

Tracked upcoming hardware, telemetry, and programming milestones for **Armory Fit** (`N:\Documents\Antigravity\Strength and Conditioning`).

1. **Full Home-Gym Equipment, Machine & Custom-Rigged Exercise Inventory Walkthrough with Dave**
   - Fill out [ARMORY_EQUIPMENT_SETUP.md](./ARMORY_EQUIPMENT_SETUP.md): audit and document every bar, rack attachment, cable tower rigging, standalone machine, bench/handle setup, and custom-rigged movement Dave uses in his garage/armory so `SKILL.md` and `src/lifts/library.ts` match 100% of his actual facility.
   - *(Confirmed `v0.37`: Dave does **not** own a Safety Squat Bar / SSB — scrubbed from Armory Fit skill docs.)*

2. **Smart Treadmill (`Horizon T101 Pod`) *(Shipped — `v0.118+`, [cardio_hardware.md](./context/cardio_hardware.md))***
   - Built and calibrated `Horizon T101 Pod` XIAO ESP32-C6 (`192.168.1.9` / `Treadmill-C6-Pod.local`, FTMS `0x2ACD` + RSC `0x2A53`, `speed_scale = 1.0525`, 1 Hz LAN HTTP failover) and shipped the unified `#/treadmill` Galloway/Freestyle cockpit (`D012`).

3. **Spin Bike (`Bowflex C7 + SS2K`) Calibration**
   - Calibrate resistance steps against Dave's power pedals (`128–130 W @ 82–88 RPM` Zone 2) and wire the interactive `#/spin` ERG / Zone 2 HUD alongside MyWhoosh reconciliation.

4. **Armory Live Wall Display / Wallboard Stream & Voice Stack *(Shipped — [ARMORY_AV_TECH_SETUP.md](./ARMORY_AV_TECH_SETUP.md) & [ARMORY_CLICKER_MASTER_REFERENCE.md](./ARMORY_CLICKER_MASTER_REFERENCE.md))***
   - `v0.38`–`v0.80+` shipped the 32" Fire TV Wallboard (`:8766/wallboard` + ADB auto-wake), PowerConf S330 Room Mic (`small.en beam=1`, `openWakeWord`, Line-In AEC, Kokoro GPU / ElevenLabs TTS), and ArmoryClicker (`Rev v3.4.0` 3-mode Wi-Fi + ESP-NOW PTT + Always-Hot Mic).

## Ruck follow-ups (planned slot shipped v0.117)
- [x] Outdoor ruck: GPS distance + route tracking (v0.118: @capacitor/geolocation, location FGS type, route on summary/detail/share card)
- [x] Indoor ruck: link smart treadmill (speed / incline / distance) via Horizon T101 Pod + Pandolf kcal + TV Wallboard Ruck Coach
- [x] Write actual distance onto the saved ruck + Intervals upload (GPS TCX with Position/Distance)

