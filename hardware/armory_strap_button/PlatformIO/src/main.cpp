#include <Arduino.h>
#include <ArduinoJson.h>
#include <ArduinoOTA.h>
#include <ESPmDNS.h>
#include <HTTPClient.h>
#include <Preferences.h>
#include <Update.h>
#include <WebServer.h>
#include <WiFi.h>
#include <WiFiUdp.h>
#include <driver/gpio.h>
#include <driver/rtc_io.h>
#include <driver/usb_serial_jtag.h>
#include <esp_sleep.h>
#include <math.h>

#include "pins_config.h"
#include "secrets.h"
#include "ota_rescue.h"
#include "button_engine.h"
#include "mic_i2s.h"
#include "espnow_link.h"
#include "haptic.h"
#include "web_ui.h"

WebServer server(80);
Preferences prefs;
ButtonEngine buttons;
MicI2S mic;
EspNowLink espnow;
HapticDriver haptic;
WiFiUDP keepaliveUdp;

static uint64_t gWakeMask = 0;
static bool gSafeRescueMode = false;
static bool gUseEspNow = false;
static bool gHotMicMode = false;
static String gTransportMode = "wifi";
static uint32_t gEspNowLastHeartbeatMs = 0;
static uint32_t gEspNowLastPairPingMs = 0;
static uint32_t gEspNowUnpairedSinceMs = 0;
static bool gEspNowBootSent = false;
static bool gPanicClearedThisBoot = false;
static uint32_t gLastActivityMs = 0;
static uint32_t gLastBtnTouchSeenMs = 0;
static uint32_t gLastEventSeqSeen = 0;
static uint32_t gWifiDrops = 0;
static uint32_t gWifiLostSinceMs = 0;
static uint32_t gLastRetryMs = 0;
static uint32_t gLastKeepaliveMs = 0;
static bool gWasConnected = false;
static bool gRtcFallbackDone = false;
static bool gDhcpFallbackDone = false;
static uint32_t gTriggersSent = 0;
static String gLastAction = "none";
static uint32_t gBaseAwakeSec = 0;
static uint32_t gLastSavedAwakeSec = 0;
static uint16_t gSleepMin = DEFAULT_SLEEP_MIN;
static uint32_t gSleepTimeoutMs = WORKOUT_AWAKE_MS;
static uint8_t gMicGain = DEFAULT_MIC_GAIN;
static bool gPttTrueMode = true;
static uint16_t gPttTailMs = DEFAULT_PTT_TAIL_MS;
static bool gHapticEnabled = true;
static uint16_t gHapticMs = DEFAULT_HAPTIC_MS;
static bool gBootTelemetrySent = false;
static uint8_t gBootTelemetryAttempts = 0;
static uint32_t gLastBootTelemTryMs = 0;
static uint32_t gWifiConnectedAtMs = 0;
static uint32_t gLastTelemetryMs = 0;
static bool gLastUsbPlugged = false;
static uint32_t gUsbChangeSeenMs = 0;
static uint32_t gVoiceBoostUntilMs = 0;
static bool gWifiBoostActive = false;
static uint16_t gWakeBattMv = 0;
static bool gWakeBattValid = false;
static volatile uint32_t gWakeFirstReleaseMs = 0;
static volatile uint32_t gWakeLastReleaseMs = 0;
static volatile uint8_t  gWakePreTapCount = 0;
static volatile uint32_t gWakeLastEdgeUs = 0;
static volatile bool     gWakeIsrPinLow = true;

static void IRAM_ATTR onWakeBtnIsr() {
  const uint32_t nowUs = micros();
  const bool isLow = (gpio_get_level(static_cast<gpio_num_t>(PIN_BTN1)) == 0);
  if (isLow == gWakeIsrPinLow) return;
  if ((nowUs - gWakeLastEdgeUs) < (DEBOUNCE_MS * 1000UL)) return;
  gWakeLastEdgeUs = nowUs;
  gWakeIsrPinLow = isLow;
  const uint32_t nowMs = max<uint32_t>(1UL, nowUs / 1000UL);
  if (!isLow) {
    if (gWakeFirstReleaseMs == 0) gWakeFirstReleaseMs = nowMs;
    gWakeLastReleaseMs = nowMs;
    if (gWakePreTapCount < 3) gWakePreTapCount = gWakePreTapCount + 1;
  }
}

static void enterDeepSleep(const char* reason = "idle_timeout");

RTC_DATA_ATTR static RtcWifiCache gRtcWifi = {};
RTC_DATA_ATTR static RtcBootDiag  gDiag = {};
RTC_DATA_ATTR static bool         gForceWifiOtaNextBoot = false;
RTC_DATA_ATTR static uint16_t     gEspNowSeq = 0;
RTC_DATA_ATTR static uint16_t     gEspNowStreamId = 0;
RTC_DATA_ATTR static uint16_t     gRtcLastSleepRestMv = 0;
RTC_DATA_ATTR static uint32_t     gRtcLastSleepAwakeSec = 0;

static constexpr uint32_t AWAKE_NVS_SAVE_INTERVAL_SEC = 3600UL;

static void saveAwakeCounter() {
  const uint32_t nowSec = millis() / 1000UL;
  const uint32_t total = gBaseAwakeSec + nowSec;
  if (prefs.getULong("awake_s", UINT32_MAX) != total) {
    prefs.putULong("awake_s", total);
  }
  gLastSavedAwakeSec = nowSec;
}

static void readBatteryTelemetry(int& pct, float& volts, const char*& source) {
  pinMode(PIN_BATT_ADC, INPUT_PULLDOWN);
  delayMicroseconds(250);
  int pdMv = analogReadMilliVolts(PIN_BATT_ADC);
  pinMode(PIN_BATT_ADC, INPUT);
  if (pdMv >= 200) {
    delay(1);
    (void)analogReadMilliVolts(PIN_BATT_ADC);
    uint32_t sumMv = 0;
    for (int i = 0; i < 16; ++i) {
      delayMicroseconds(250);
      sumMv += analogReadMilliVolts(PIN_BATT_ADC);
    }
    volts = (sumMv / 16.0f) * 2.0f * BATT_ADC_CAL / 1000.0f;
    source = "adc_a0";
    if (volts >= 4.18f) pct = 100;
    else if (volts >= 4.05f) pct = static_cast<int>(85.0f + (volts - 4.05f) * 15.0f / 0.13f);
    else if (volts >= 3.85f) pct = static_cast<int>(55.0f + (volts - 3.85f) * 30.0f / 0.20f);
    else if (volts >= 3.70f) pct = static_cast<int>(20.0f + (volts - 3.70f) * 35.0f / 0.15f);
    else if (volts > 3.30f) pct = static_cast<int>((volts - 3.30f) * 20.0f / 0.40f);
    else pct = 0;
    return;
  }

  volts = -1.0f;
  source = "estimate";
  const uint32_t totalAwakeSec = gBaseAwakeSec + (millis() / 1000UL);
  const float capSec = (BATT_CAPACITY_MAH / BATT_ACTIVE_MA) * 3600.0f;
  const float remFrac = max(0.0f, 1.0f - (static_cast<float>(totalAwakeSec) / capSec));
  pct = static_cast<int>(roundf(remFrac * 100.0f));
}

static void selectCeramicAntenna(bool enable) {
  rtc_gpio_hold_dis(static_cast<gpio_num_t>(PIN_RF_SW_PWR));
  gpio_hold_dis(static_cast<gpio_num_t>(PIN_RF_SW_PWR));
  rtc_gpio_deinit(static_cast<gpio_num_t>(PIN_RF_SW_PWR));
  pinMode(PIN_RF_SW_PWR, OUTPUT);
  pinMode(PIN_RF_SW_CFG, OUTPUT);
  if (enable) {
    digitalWrite(PIN_RF_SW_PWR, LOW);
    digitalWrite(PIN_RF_SW_CFG, LOW);
  } else {
    digitalWrite(PIN_RF_SW_PWR, HIGH);
  }
}

static void setMicPower(bool on) {
  if (on) {
    gpio_reset_pin(static_cast<gpio_num_t>(PIN_MIC_PWR));
    pinMode(PIN_MIC_PWR, OUTPUT);
    gpio_set_drive_capability(static_cast<gpio_num_t>(PIN_MIC_PWR), GPIO_DRIVE_CAP_3);
    digitalWrite(PIN_MIC_PWR, HIGH);
    delay(5);  // settle 0.1uF decoupling cap on INMP441 breakout before I2S init
  } else {
    // Disable I2S lines first so an unpowered mic cannot phantom-power via ESD diodes
    gpio_set_direction(static_cast<gpio_num_t>(PIN_MIC_WS), GPIO_MODE_DISABLE);
    gpio_pullup_dis(static_cast<gpio_num_t>(PIN_MIC_WS));
    gpio_pulldown_dis(static_cast<gpio_num_t>(PIN_MIC_WS));
    gpio_set_direction(static_cast<gpio_num_t>(PIN_MIC_SD), GPIO_MODE_DISABLE);
    gpio_pullup_dis(static_cast<gpio_num_t>(PIN_MIC_SD));
    gpio_pulldown_dis(static_cast<gpio_num_t>(PIN_MIC_SD));
    // Actively discharge breakout 0.1uF decoupling cap to 0V, then float high-Z
    pinMode(PIN_MIC_PWR, OUTPUT);
    digitalWrite(PIN_MIC_PWR, LOW);
    delay(5);
    gpio_set_direction(static_cast<gpio_num_t>(PIN_MIC_PWR), GPIO_MODE_DISABLE);
    gpio_pullup_dis(static_cast<gpio_num_t>(PIN_MIC_PWR));
    gpio_pulldown_dis(static_cast<gpio_num_t>(PIN_MIC_PWR));
  }
}

static void blinkLed(int count, int onMs = 45, int offMs = 55) {
  for (int i = 0; i < count; ++i) {
    digitalWrite(PIN_LED, LOW);
    delay(onMs);
    digitalWrite(PIN_LED, HIGH);
    if (i + 1 < count) delay(offMs);
  }
}

static void setVoiceWifiBoost(bool on) {
  if (gWifiBoostActive != on) {
    gWifiBoostActive = on;
    setCpuFrequencyMhz(on ? 160 : 80);
    WiFi.setSleep(on ? WIFI_PS_NONE : WIFI_PS_MIN_MODEM);
  }
}

static void onWifiAssociated(uint32_t now) {
  gWasConnected = true;
  gWifiConnectedAtMs = now;
  gRtcFallbackDone = true;
  gDhcpFallbackDone = true;
  gWifiLostSinceMs = 0;
  if (gDiag.lastWifiMs == 0) {
    gDiag.lastWifiMs = now;
  }
  gRtcWifi.channel = static_cast<uint8_t>(WiFi.channel());
  const uint8_t* bssid = WiFi.BSSID();
  if (bssid) memcpy(gRtcWifi.bssid, bssid, 6);
  gRtcWifi.ip = static_cast<uint32_t>(WiFi.localIP());
  gRtcWifi.gw = static_cast<uint32_t>(WiFi.gatewayIP());
  gRtcWifi.mask = static_cast<uint32_t>(WiFi.subnetMask());
  gRtcWifi.dns = static_cast<uint32_t>(WiFi.dnsIP());
  gRtcWifi.magic = RTC_WIFI_MAGIC;
  MDNS.end();
  if (MDNS.begin(podMdnsHostname())) MDNS.addService("http", "tcp", 80);
  ArduinoOTA.begin();
  diagLog(gDiag, "wifi=%s rssi=%d ch=%u", WiFi.localIP().toString().c_str(), WiFi.RSSI(), gRtcWifi.channel);
}

static void populateTelemetryFields(JsonDocument& doc, int battPct, float battV, const char* battSrc) {
  const uint32_t now = millis();
  const uint32_t idleElapsed = (now >= gLastActivityMs) ? (now - gLastActivityMs) : 0UL;
  const uint32_t sleepInSec = (idleElapsed < gSleepTimeoutMs) ? ((gSleepTimeoutMs - idleElapsed) / 1000UL) : 0;
  doc["batt_pct"] = battPct;
  doc["batt_v"] = battV;
  doc["batt_source"] = battSrc;
  doc["usb_plugged"] = usb_serial_jtag_is_connected();
  doc["awake_sec"] = gBaseAwakeSec + (now / 1000UL);
  doc["uptime_sec"] = now / 1000UL;
  doc["boot_count"] = gDiag.bootCount;
  doc["sleep_count"] = gDiag.sleepCount;
  doc["panic_count"] = gDiag.panicCount;
  doc["reset_reason"] = resetReasonName(static_cast<esp_reset_reason_t>(gDiag.lastResetReason));
  doc["rssi"] = WiFi.RSSI();
  doc["wifi_ms"] = gDiag.lastWifiMs;
  doc["sleep_min"] = gSleepMin;
  doc["sleep_in_sec"] = sleepInSec;
  doc["long_press_ms"] = buttons.longPressMs;
  doc["multi_tap_ms"] = buttons.multiTapMs;
  doc["ptt_mode"] = gPttTrueMode ? "true_ptt" : "vad_latch";
  doc["ptt_tail_ms"] = gPttTailMs;
  doc["haptic_enabled"] = gHapticEnabled;
  doc["haptic_ms"] = gHapticMs;
  doc["ip"] = WiFi.localIP().toString();
  doc["rev"] = FW_REVISION;
  doc["pod"] = isDualMicPod() ? "d2_dual_mic" : "single_mic";
  if (gWakeBattValid && gWakeBattMv > 0) {
    doc["wake_rest_v"] = gWakeBattMv / 1000.0f;
  }
  if (gRtcLastSleepRestMv > 0) {
    doc["prev_sleep_rest_v"] = gRtcLastSleepRestMv / 1000.0f;
    doc["prev_sleep_awake_sec"] = gRtcLastSleepAwakeSec;
  }
}

static bool sendClickerTelemetry(const char* eventName, const char* note = nullptr) {
  if (WiFi.status() != WL_CONNECTED) return false;
  int battPct = 100;
  float battV = -1.0f;
  const char* battSrc = "estimate";
  readBatteryTelemetry(battPct, battV, battSrc);

  HTTPClient http;
  http.setTimeout(2000);
  http.begin(OPTIPLEX_TELEMETRY_URL);
  http.addHeader("Content-Type", "application/json");
  JsonDocument doc;
  doc["source"] = "armoryclicker";
  doc["event"] = eventName;
  if (note && note[0] != '\0') doc["note"] = note;
  populateTelemetryFields(doc, battPct, battV, battSrc);
  String payload;
  serializeJson(doc, payload);
  int code = http.POST(payload);
  http.end();
  diagLog(gDiag, "telem:%s=%d", eventName, code);
  return (code >= 200 && code < 300);
}

static uint8_t mapActionCode(const char* action) {
  if (strcmp(action, "check") == 0) return ACT_CHECK;
  if (strcmp(action, "record") == 0) return ACT_RECORD;
  if (strcmp(action, "undo") == 0) return ACT_UNDO;
  if (strcmp(action, "voice") == 0) return ACT_VOICE_START;
  if (strcmp(action, "boot") == 0) return ACT_BOOT;
  if (strcmp(action, "heartbeat") == 0) return ACT_HEARTBEAT;
  if (strcmp(action, "sleep") == 0) return ACT_SLEEP;
  return ACT_PING;
}

static String normalizeTransportMode(const char* raw) {
  if (!raw) return "wifi";
  if (strcmp(raw, "espnow_hot") == 0) return "espnow_hot";
  if (strcmp(raw, "espnow_ptt") == 0 || strcmp(raw, "espnow") == 0) return "espnow_ptt";
  return "wifi";
}

static uint8_t currentModeCode() {
  if (gTransportMode == "espnow_hot") return MODE_ESPNOW_HOT;
  if (gTransportMode == "espnow_ptt") return MODE_ESPNOW_PTT;
  return MODE_WIFI;
}

static void applyRemoteModeCommand(uint8_t modeCode) {
  if (modeCode == MODE_WIFI) {
    gTransportMode = "wifi";
    prefs.putString("transport", gTransportMode);
    saveAwakeCounter();
    gForceWifiOtaNextBoot = true;
    diagLog(gDiag, "remote mode -> wifi (reboot)");
    delay(20);
    ESP.restart();
    return;
  }
  if (modeCode == MODE_ESPNOW_PTT && gTransportMode != "espnow_ptt") {
    gTransportMode = "espnow_ptt";
    gHotMicMode = false;
    prefs.putString("transport", gTransportMode);
    mic.disableNow();
    gLastActivityMs = millis();
    diagLog(gDiag, "remote mode -> espnow_ptt");
  } else if (modeCode == MODE_ESPNOW_HOT && gTransportMode != "espnow_hot") {
    gTransportMode = "espnow_hot";
    gHotMicMode = true;
    prefs.putString("transport", gTransportMode);
    gEspNowLastHeartbeatMs = millis();
    gLastActivityMs = millis();
    diagLog(gDiag, "remote mode -> espnow_hot");
  }
}

static bool sendEspNowTelemetry(uint8_t actionCode, bool refreshAdc = true) {
  if (!gUseEspNow || !espnow.isReady()) return false;
  if (++gEspNowSeq == 0) gEspNowSeq = 1;

  uint16_t battMv = gWakeBattMv;
  bool battValid = gWakeBattValid;
  if (refreshAdc) {
    int pct = 100;
    float volts = -1.0f;
    const char* src = "estimate";
    readBatteryTelemetry(pct, volts, src);
    battValid = (strcmp(src, "adc_a0") == 0);
    battMv = (volts > 0.1f) ? static_cast<uint16_t>(roundf(volts * 1000.0f)) : 0U;
  }

  EspNowButtonPkt pkt = {};
  pkt.magic = ESPNOW_MAGIC;
  pkt.type = PKT_BUTTON;
  pkt.seq = gEspNowSeq;
  pkt.action = actionCode;
  pkt.gesture = GEST_SINGLE;
  pkt.flags = (battValid ? 0x02 : 0x00)
            | (mic.isReady() ? 0x04 : 0x00)
            | (gHotMicMode ? 0x08 : 0x00);
  pkt.mode_code = currentModeCode();
  pkt.batt_mv = battMv;
  pkt.awake_sec = gBaseAwakeSec + (millis() / 1000UL);
  pkt.boot_count = static_cast<uint16_t>(gDiag.bootCount & 0xFFFFU);
  pkt.wake_ms = static_cast<uint16_t>(min<uint32_t>(millis(), 65535UL));
  pkt.stream_id = 0;

  uint8_t ackCmd = ACK_OK;
  uint8_t ackArg = 0;
  const bool ok = espnow.sendButtonAndWaitAck(pkt, ackCmd, ackArg, 140);
  if (!ok) return false;

  if (actionCode != ACT_SLEEP) {
    if (ackCmd == ACK_ENTER_WIFI_OTA) {
      saveAwakeCounter();
      gForceWifiOtaNextBoot = true;
      delay(20);
      ESP.restart();
      return true;
    }
    if (ackCmd == ACK_SLEEP_NOW) {
      enterDeepSleep("espnow_cmd");
      return true;
    }
    if (ackCmd == ACK_SET_MODE && ackArg != MODE_UNCHANGED) {
      applyRemoteModeCommand(ackArg);
    }
  }
  return true;
}

static uint8_t mapGestureCode(const char* gesture) {
  if (strcmp(gesture, "single") == 0) return GEST_SINGLE;
  if (strcmp(gesture, "double") == 0) return GEST_DOUBLE;
  if (strcmp(gesture, "triple") == 0) return GEST_TRIPLE;
  if (strcmp(gesture, "long") == 0) return GEST_LONG;
  if (strcmp(gesture, "wake_single") == 0) return GEST_WAKE_SINGLE;
  if (strcmp(gesture, "wake_double") == 0) return GEST_WAKE_DOUBLE;
  if (strcmp(gesture, "wake_triple") == 0) return GEST_WAKE_TRIPLE;
  if (strcmp(gesture, "wake_long") == 0) return GEST_WAKE_LONG;
  return GEST_SINGLE;
}

static void onButtonActionEspNow(const char* action, uint8_t btnId, const char* gesture) {
  const bool isVoice = (strcmp(action, "voice") == 0);
  uint16_t streamId = 0;
  if (isVoice) {
    gEspNowStreamId++;
    if (gEspNowStreamId == 0 || gEspNowStreamId > 60000U) {
      gEspNowStreamId = 1;
    }
    streamId = gEspNowStreamId;
    mic.prewarm();
  }
  if (++gEspNowSeq == 0) gEspNowSeq = 1;

  int battPct = 100;
  float battV = -1.0f;
  const char* battSrc = "estimate";
  uint16_t battMv = gWakeBattMv;
  bool battValid = gWakeBattValid;
  if (!battValid && !isVoice) {
    readBatteryTelemetry(battPct, battV, battSrc);
    battValid = (strcmp(battSrc, "adc_a0") == 0);
    battMv = (battV > 0.1f) ? static_cast<uint16_t>(roundf(battV * 1000.0f)) : 0U;
  }

  EspNowButtonPkt pkt = {};
  pkt.magic = ESPNOW_MAGIC;
  pkt.type = PKT_BUTTON;
  pkt.seq = gEspNowSeq;
  pkt.action = mapActionCode(action);
  pkt.gesture = mapGestureCode(gesture);
  pkt.flags = (strncmp(gesture, "wake_", 5) == 0 ? 0x01 : 0x00)
            | (battValid ? 0x02 : 0x00)
            | (mic.isReady() ? 0x04 : 0x00)
            | (gHotMicMode ? 0x08 : 0x00)
            | (gPttTrueMode ? 0x10 : 0x00);
  pkt.mode_code = currentModeCode();
  pkt.batt_mv = battMv;
  pkt.awake_sec = gBaseAwakeSec + (millis() / 1000UL);
  pkt.boot_count = static_cast<uint16_t>(gDiag.bootCount & 0xFFFFU);
  pkt.wake_ms = static_cast<uint16_t>(min<uint32_t>(millis(), 65535UL));
  pkt.stream_id = streamId;

  uint8_t ackCmd = ACK_OK;
  uint8_t ackArg = 0;
  const uint32_t t0 = millis();
  const bool ok = espnow.sendButtonAndWaitAck(pkt, ackCmd, ackArg, 150);
  gDiag.lastHttpMs = millis() - t0;
  if (!ok) {
    diagLog(gDiag, "espnow FAIL (%s)", action);
    blinkLed(3, 25, 30);
    return;
  }

  gTriggersSent++;
  diagLog(gDiag, "espnow=%s ack=%u (%lums)", action, static_cast<unsigned>(ackCmd), static_cast<unsigned long>(gDiag.lastHttpMs));

  if (ackCmd == ACK_ENTER_WIFI_OTA) {
    saveAwakeCounter();
    gForceWifiOtaNextBoot = true;
    delay(20);
    ESP.restart();
    return;
  }
  if (ackCmd == ACK_SLEEP_NOW) {
    enterDeepSleep("espnow_cmd");
    return;
  }
  if (ackCmd == ACK_SET_MODE && ackArg != MODE_UNCHANGED) {
    applyRemoteModeCommand(ackArg);
  }

  if (!isVoice) {
    return;
  }

  if (!mic.ensureEnabled()) {
    EspNowAudioEndPkt endPkt = {ESPNOW_MAGIC, PKT_AUDIO_END, streamId, 0, battMv, 2, 0};
    espnow.sendAudioEnd(endPkt);
    return;
  }

  espnow.clearStopFlag(streamId);
  ImaAdpcmState adpcmSt = {};
  int16_t pcmBlk[ESPNOW_AUDIO_SAMPLES];
  uint16_t chunkSeq = 0;
  uint8_t endReason = 0;  // 0 = max_sec, 1 = server_stop, 2 = mic_err, 3 = ptt_release
  uint32_t highSinceMs = 0UL;
  uint32_t releaseAtMs = (gPttTrueMode && digitalRead(PIN_BTN1) == HIGH) ? millis() : 0UL;

  while (chunkSeq < 240) {
    if (gPttTrueMode) {
      if (releaseAtMs == 0UL) {
        if (digitalRead(PIN_BTN1) == HIGH) {
          const uint32_t nowPtt = millis();
          if (highSinceMs == 0UL) highSinceMs = nowPtt;
          else if ((nowPtt - highSinceMs) >= 15UL) releaseAtMs = nowPtt;
        } else {
          highSinceMs = 0UL;
        }
      }
      if (releaseAtMs > 0UL && (millis() - releaseAtMs) >= gPttTailMs) {
        endReason = 3;
        break;
      }
    }
    if (espnow.stopRequestedFor(streamId)) {
      endReason = 1;
      break;
    }
    const size_t nRead = mic.readPcmBlock(pcmBlk, ESPNOW_AUDIO_SAMPLES, static_cast<float>(gMicGain), 100);
    if (espnow.stopRequestedFor(streamId)) {
      endReason = 1;
      break;
    }
    if (nRead == 0) {
      endReason = 2;
      break;
    }
    EspNowAudioPkt apkt = {};
    apkt.magic = ESPNOW_MAGIC;
    apkt.type = PKT_AUDIO;
    apkt.stream_id = streamId;
    apkt.chunk_seq = chunkSeq;
    int16_t blkPred = 0;
    uint8_t blkIdx = 0;
    apkt.n_bytes = static_cast<uint8_t>(
        imaAdpcmEncodeBlock(pcmBlk, nRead, apkt.data, blkPred, blkIdx, adpcmSt));
    apkt.pred = blkPred;
    apkt.step_idx = blkIdx;
    espnow.sendAudioChunk(apkt);
    chunkSeq++;
    gLastActivityMs = millis();
    if ((chunkSeq & 3U) == 0U) {
      yield();
    }
  }

  EspNowAudioEndPkt endPkt = {};
  endPkt.magic = ESPNOW_MAGIC;
  endPkt.type = PKT_AUDIO_END;
  endPkt.stream_id = streamId;
  endPkt.total_chunks = chunkSeq;
  endPkt.batt_mv = battMv;
  endPkt.reason = endReason;
  espnow.sendAudioEnd(endPkt);
  if (!gHotMicMode) {
    mic.disableNow();
  }
  gLastActivityMs = millis();
}

static void startFreshWifiScan(bool useDhcp) {
  gRtcWifi.magic = 0;
  WiFi.disconnect(false, true);  // Erase stale BSSID/channel without shutting off STA radio (wifioff=false ESP32-C6 fix)
  delay(150);  // Let ESP-IDF STA state settle before fresh config + scan
  if (useDhcp) {
    WiFi.config(INADDR_NONE, INADDR_NONE, INADDR_NONE);
  } else {
    WiFi.config(
        podStaticIp(),
        IPAddress(STATIC_GW_OCTETS[0], STATIC_GW_OCTETS[1], STATIC_GW_OCTETS[2], STATIC_GW_OCTETS[3]),
        IPAddress(STATIC_MASK_OCTETS[0], STATIC_MASK_OCTETS[1], STATIC_MASK_OCTETS[2], STATIC_MASK_OCTETS[3]),
        IPAddress(STATIC_DNS_OCTETS[0], STATIC_DNS_OCTETS[1], STATIC_DNS_OCTETS[2], STATIC_DNS_OCTETS[3]));
  }
  WiFi.begin(WIFI_SSID, WIFI_PASS);
}

static void triggerHapticForAction(const char* action) {
  if (!action) return;
  if (strcmp(action, "check") == 0) haptic.play(HapticPattern::TICK);
  else if (strcmp(action, "record") == 0) haptic.play(HapticPattern::DOUBLE_TICK);
  else if (strcmp(action, "undo") == 0) haptic.play(HapticPattern::TRIPLE_TICK);
  else if (strcmp(action, "voice") == 0) haptic.play(HapticPattern::VOICE_READY);
}

static void onButtonAction(const char* action, uint8_t btnId, const char* gesture) {
  gLastActivityMs = millis();
  gLastAction = String(action) + ":" + String(gesture);
  diagLog(gDiag, "btn%u:%s -> %s", btnId, gesture, action);
  triggerHapticForAction(action);

  if (gUseEspNow) {
    onButtonActionEspNow(action, btnId, gesture);
    return;
  }

  const bool isVoice = (strcmp(action, "voice") == 0);
  if (isVoice) {
    setVoiceWifiBoost(true);
    gVoiceBoostUntilMs = millis() + 6500UL;
    mic.prewarm();
    mic.startRingCapture(static_cast<float>(gMicGain), isDualMicPod());
  }

  // If waking from sleep or reconnecting, finish association (fresh static scan at 4.0s; DHCP deferred to 9.0s)
  uint32_t waitStart = millis();
  while (WiFi.status() != WL_CONNECTED && (millis() - waitStart) < WIFI_CONNECT_TIMEOUT_MS) {
    const uint32_t elapsed = millis() - waitStart;
    if (!gRtcFallbackDone && elapsed >= WIFI_RTC_FALLBACK_MS) {
      gRtcFallbackDone = true;
      gLastRetryMs = millis();
      startFreshWifiScan(false);
      diagLog(gDiag, "wifi fresh static scan");
    }
    if (isVoice) {
      mic.pumpWarmup();
    }
    server.handleClient();
    delay(10);
  }

  if (WiFi.status() == WL_CONNECTED) {
    if (!gWasConnected) {
      onWifiAssociated(millis());
    }
    int battPct = 100;
    float battV = -1.0f;
    const char* battSrc = "estimate";
    readBatteryTelemetry(battPct, battV, battSrc);

    const uint32_t tHttp0 = millis();
    HTTPClient http;
    http.setTimeout(2500);
    http.begin(OPTIPLEX_TRIGGER_URL);
    http.addHeader("Content-Type", "application/json");
    JsonDocument doc;
    doc["action"] = action;
    doc["source"] = "armoryclicker";
    doc["button"] = btnId;
    doc["gesture"] = gesture;
    populateTelemetryFields(doc, battPct, battV, battSrc);
    doc["mic_ready"] = mic.isReady();
    doc["mic_gain"] = gMicGain;
    doc["ptt_mode"] = gPttTrueMode ? "true_ptt" : "vad_latch";
    doc["ptt_tail_ms"] = gPttTailMs;
    doc["mic_ip"] = WiFi.localIP().toString();
    doc["mic_url"] = String("http://") + WiFi.localIP().toString()
        + (isDualMicPod() ? "/api/mic/record?sec=" : "/api/mic/record?sec=")
        + String(DEFAULT_PTT_MAX_SEC)
        + (isDualMicPod() ? "&ch=2&gain=" : "&gain=")
        + String(gMicGain)
        + "&ptt=" + (gPttTrueMode ? "1" : "0")
        + "&tail_ms=" + String(gPttTailMs);
    String payload;
    serializeJson(doc, payload);
    int code = http.POST(payload);
    http.end();
    gDiag.lastHttpMs = millis() - tHttp0;
    if (code >= 200 && code < 300) {
      gTriggersSent++;
      diagLog(gDiag, "post=%d (%lums)", code, static_cast<unsigned long>(gDiag.lastHttpMs));
      if (!isVoice) {
        int blinks = 1;
        if (strcmp(action, "undo") == 0) blinks = 3;
        else if (strcmp(action, "record") == 0) blinks = 2;
        blinkLed(blinks, 35, 50);
      }
    } else {
      if (isVoice) {
        mic.stopRingCapture();
        setVoiceWifiBoost(false);
        gVoiceBoostUntilMs = 0;
      }
      diagLog(gDiag, "post FAIL (%d)", code);
      blinkLed(4, 25, 30);
    }
  } else {
    if (isVoice) {
      mic.stopRingCapture();
      setVoiceWifiBoost(false);
      gVoiceBoostUntilMs = 0;
    }
    diagLog(gDiag, "wifi timeout before trigger");
    blinkLed(4, 25, 30);
  }
}

static void maintainWifiHealth(uint32_t now) {
  if (WiFi.status() == WL_CONNECTED) {
    if (!gWasConnected) {
      onWifiAssociated(now);
    }
    if (now - gLastKeepaliveMs >= 60000UL) {
      gLastKeepaliveMs = now;
      IPAddress gw = WiFi.gatewayIP();
      if (gw != IPAddress(0, 0, 0, 0)) {
        keepaliveUdp.beginPacket(gw, 9);
        keepaliveUdp.write(static_cast<uint8_t>(0));
        keepaliveUdp.endPacket();
      }
    }
    return;
  }

  if (gWasConnected) {
    gWasConnected = false;
    gWifiLostSinceMs = now;
    gLastRetryMs = now;
    gWifiDrops++;
    diagLog(gDiag, "wifi dropped #%lu", static_cast<unsigned long>(gWifiDrops));
    WiFi.disconnect(false);
    delay(25);
    WiFi.begin(WIFI_SSID, WIFI_PASS);
    return;
  }
  if (!gWasConnected && !gRtcFallbackDone && now >= WIFI_RTC_FALLBACK_MS) {
    gRtcFallbackDone = true;
    gLastRetryMs = now;
    startFreshWifiScan(false);
    diagLog(gDiag, "wifi fresh static scan");
    return;
  }
  if (!gWasConnected && !gDhcpFallbackDone && now >= WIFI_DHCP_FALLBACK_MS) {
    gDhcpFallbackDone = true;
    gLastRetryMs = now;
    startFreshWifiScan(true);
    diagLog(gDiag, "wifi dhcp fallback");
    return;
  }
  if (gWifiLostSinceMs == 0) gWifiLostSinceMs = now;
  if (now - gLastRetryMs >= WIFI_RETRY_INTERVAL_MS) {
    gLastRetryMs = now;
    WiFi.disconnect(false, true);
    delay(150);
    WiFi.begin(WIFI_SSID, WIFI_PASS);
  }
  if (!usb_serial_jtag_is_connected() && (now - gWifiLostSinceMs >= WIFI_OFFLINE_SLEEP_MS)) {
    diagLog(gDiag, "wifi 45s offline -> deep sleep");
    enterDeepSleep("wifi_offline");
  }
  if (usb_serial_jtag_is_connected() && (now - gWifiLostSinceMs >= 90000UL)) {
    diagLog(gDiag, "wifi 90s offline -> sw reboot");
    saveAwakeCounter();
    ESP.restart();
  }
}

static void enterDeepSleep(const char* reason) {
  gDiag.sleepCount++;
  diagLog(gDiag, "enter_sleep reason=%s", reason ? reason : "idle");
  saveAwakeCounter();
  prefs.putString("last_evt", gDiag.logLines[(gDiag.logHead + DIAG_LOG_CAP - 1) % DIAG_LOG_CAP]);
  if (gUseEspNow) {
    if (gHotMicMode || (reason && strcmp(reason, "espnow_cmd") == 0) || (reason && strcmp(reason, "idle_timeout") == 0)) {
      sendEspNowTelemetry(ACT_SLEEP, true);
    }
  } else {
    sendClickerTelemetry("sleep", reason);
  }

  // Wait up to 2s if switch is held LOW so release does not spuriously wake
  uint32_t waitRel = millis();
  while (digitalRead(PIN_BTN1) == LOW && (millis() - waitRel) < 2000UL) {
    delay(10);
  }

  // Tear down servers + I2S mic + ESP-NOW/Wi-Fi PHY cleanly BEFORE turning off antenna switch or calling esp_deep_sleep_start()
  setVoiceWifiBoost(false);
  mic.stopRingCapture();
  mic.end();
  if (gUseEspNow) {
    espnow.end();
  } else {
    server.stop();
    MDNS.end();
    WiFi.disconnect(true, false);
  }
  WiFi.mode(WIFI_OFF);
  delay(35);

  // Cleanly power down LED, haptic, RF switch, and mics BEFORE sampling post-radio zero-load sleep voltage
  haptic.stop();
  digitalWrite(PIN_LED, HIGH);
  selectCeramicAntenna(false);
  setMicPower(false);
  delay(45);

  {
    int sPct = 100;
    float sV = -1.0f;
    const char* sSrc = "estimate";
    readBatteryTelemetry(sPct, sV, sSrc);
    if (strcmp(sSrc, "adc_a0") == 0 && sV > 0.1f) {
      gRtcLastSleepRestMv = static_cast<uint16_t>(roundf(sV * 1000.0f));
      gRtcLastSleepAwakeSec = gBaseAwakeSec + (millis() / 1000UL);
    }
  }

  // Configure HP digital pads explicitly for deep sleep (SLP_SEL=1)
  auto sleepHpPad = [](int pin, gpio_pull_mode_t pullMode) {
    const gpio_num_t g = static_cast<gpio_num_t>(pin);
    gpio_set_direction(g, GPIO_MODE_DISABLE);
    gpio_pullup_dis(g);
    gpio_pulldown_dis(g);
    gpio_sleep_set_direction(g, GPIO_MODE_DISABLE);
    gpio_sleep_set_pull_mode(g, pullMode);
    gpio_sleep_sel_en(g);
  };
  sleepHpPad(PIN_LED, GPIO_FLOATING);  // Active-LOW LED tied to +3V3
  sleepHpPad(PIN_RF_SW_CFG, GPIO_PULLDOWN_ONLY);
  sleepHpPad(PIN_MIC_WS, GPIO_PULLDOWN_ONLY);
  sleepHpPad(PIN_MIC_SD, GPIO_PULLDOWN_ONLY);
  sleepHpPad(PIN_MIC_PWR, GPIO_PULLDOWN_ONLY);
  sleepHpPad(PIN_HAPTIC, GPIO_PULLDOWN_ONLY);  // Hold D10/GPIO18 LOW so 2N2222A cannot leak or buzz in deep sleep

  // Hand LP/RTC pads 0..7 explicitly to LP_IO (fixes rtcio_hal_isolate missing LP_AON.gpio_mux)
  auto holdLpLevel = [](int pin, uint32_t level) {
    const gpio_num_t g = static_cast<gpio_num_t>(pin);
    gpio_sleep_sel_dis(g);
    rtc_gpio_init(g);
    rtc_gpio_set_direction(g, RTC_GPIO_MODE_OUTPUT_ONLY);
    rtc_gpio_pullup_dis(g);
    rtc_gpio_pulldown_dis(g);
    rtc_gpio_set_level(g, level);
    rtc_gpio_hold_en(g);
  };
  // Hold INMP441 SCK LOW and FM8625H RF switch power HIGH (OFF) in LP/RTC domain
  holdLpLevel(PIN_MIC_SCK, 0);
  holdLpLevel(PIN_RF_SW_PWR, 1);

  // Isolate A0 divider midpoint and unused LP GPIOs 4..7 after LP_IO mux selection
  for (gpio_num_t g : {
           static_cast<gpio_num_t>(PIN_BATT_ADC),
           GPIO_NUM_4,
           GPIO_NUM_5,
           GPIO_NUM_6,
           GPIO_NUM_7}) {
    gpio_sleep_sel_dis(g);
    rtc_gpio_init(g);
    rtc_gpio_isolate(g);
  }

  // Pure LP/RTC EXT1 wake on PIN_BTN1 with internal LP pull-up
  gpio_sleep_sel_dis(static_cast<gpio_num_t>(PIN_BTN1));
  rtc_gpio_init(static_cast<gpio_num_t>(PIN_BTN1));
  rtc_gpio_set_direction(static_cast<gpio_num_t>(PIN_BTN1), RTC_GPIO_MODE_INPUT_ONLY);
  rtc_gpio_pulldown_dis(static_cast<gpio_num_t>(PIN_BTN1));
  rtc_gpio_pullup_en(static_cast<gpio_num_t>(PIN_BTN1));
  uint64_t mask = (1ULL << PIN_BTN1);
  if constexpr (PIN_BTN2 >= 0) {
    gpio_sleep_sel_dis(static_cast<gpio_num_t>(PIN_BTN2));
    rtc_gpio_init(static_cast<gpio_num_t>(PIN_BTN2));
    rtc_gpio_set_direction(static_cast<gpio_num_t>(PIN_BTN2), RTC_GPIO_MODE_INPUT_ONLY);
    rtc_gpio_pulldown_dis(static_cast<gpio_num_t>(PIN_BTN2));
    rtc_gpio_pullup_en(static_cast<gpio_num_t>(PIN_BTN2));
    mask |= (1ULL << PIN_BTN2);
  }
  esp_sleep_disable_wakeup_source(ESP_SLEEP_WAKEUP_ALL);
  esp_sleep_enable_ext1_wakeup_io(mask, ESP_EXT1_WAKEUP_ANY_LOW);

  if (usb_serial_jtag_is_connected()) {
    Serial.flush();
  }
  delay(15);
  esp_deep_sleep_start();
}

static void setupHttp() {
  server.on("/", HTTP_GET, []() {
    server.send_P(200, "text/html", WEB_UI_HTML);
  });

  server.on("/api/status", HTTP_GET, []() {
    int battPct = 100;
    float battV = -1.0f;
    const char* battSrc = "estimate";
    readBatteryTelemetry(battPct, battV, battSrc);
    const uint32_t now = millis();
    const uint32_t idleElapsed = (now >= gLastActivityMs) ? (now - gLastActivityMs) : 0UL;
    const uint32_t sleepInSec = (idleElapsed < gSleepTimeoutMs) ? ((gSleepTimeoutMs - idleElapsed) / 1000UL) : 0;

    JsonDocument doc;
    doc["device"] = DEVICE_NAME;
    doc["rev"] = FW_REVISION;
    doc["mode"] = buttons.mode == ButtonLayoutMode::ONE_BUTTON ? "one_button" : "two_button";
    doc["transport"] = gTransportMode;
    doc["mac"] = WiFi.macAddress();
    char rxMacStr[20];
    espnow.getRxMacString(rxMacStr, sizeof(rxMacStr));
    doc["rx_mac"] = rxMacStr;
    doc["wifi_ps"] = "min_modem";
    doc["ip"] = WiFi.localIP().toString();
    doc["mdns"] = String(podMdnsHostname()) + ".local";
    doc["pod"] = isDualMicPod() ? "d2_dual_mic" : "single_mic";
    doc["rssi"] = WiFi.RSSI();
    doc["wifi_drops"] = gWifiDrops;
    doc["triggers_sent"] = gTriggersSent;
    doc["last_action"] = gLastAction;
    doc["awake_sec"] = gBaseAwakeSec + (now / 1000UL);
    doc["sleep_min"] = gSleepMin;
    doc["sleep_in_sec"] = sleepInSec;
    doc["multi_tap_ms"] = buttons.multiTapMs;
    doc["long_press_ms"] = buttons.longPressMs;
    doc["training"] = buttons.trainingMode;
    doc["last_event_seq"] = buttons.lastEvent().seq;
    doc["last_event_label"] = buttons.lastEvent().label;
    doc["batt_pct"] = battPct;
    doc["batt_v"] = battV;
    doc["batt_source"] = battSrc;
    if (gWakeBattValid && gWakeBattMv > 0) {
      doc["wake_rest_v"] = gWakeBattMv / 1000.0f;
    }
    if (gRtcLastSleepRestMv > 0) {
      doc["prev_sleep_rest_v"] = gRtcLastSleepRestMv / 1000.0f;
      doc["prev_sleep_awake_sec"] = gRtcLastSleepAwakeSec;
    }
    doc["mic_ready"] = mic.isReady();
    doc["mic_gain"] = gMicGain;
    doc["ptt_mode"] = gPttTrueMode ? "true_ptt" : "vad_latch";
    doc["ptt_tail_ms"] = gPttTailMs;
    doc["haptic_enabled"] = gHapticEnabled;
    doc["haptic_ms"] = gHapticMs;
    doc["usb_plugged"] = usb_serial_jtag_is_connected();

    // Boot & Wake diagnostics telemetry
    doc["reset_reason"] = resetReasonName(static_cast<esp_reset_reason_t>(gDiag.lastResetReason));
    doc["safe_rescue"] = gSafeRescueMode;
    doc["boot_count"] = gDiag.bootCount;
    doc["sleep_count"] = gDiag.sleepCount;
    doc["panic_count"] = gDiag.panicCount;
    doc["consecutive_panics"] = gDiag.consecutivePanics;
    doc["wifi_ms"] = gDiag.lastWifiMs;
    doc["ready_ms"] = gDiag.lastReadyMs;
    doc["last_http_ms"] = gDiag.lastHttpMs;
    JsonArray logArr = doc["diag_log"].to<JsonArray>();
    const size_t startIdx = (gDiag.logHead + DIAG_LOG_CAP - gDiag.logCount) % DIAG_LOG_CAP;
    for (size_t i = 0; i < gDiag.logCount; ++i) {
      logArr.add(gDiag.logLines[(startIdx + i) % DIAG_LOG_CAP]);
    }

    JsonArray arr = doc["samples"].to<JsonArray>();
    for (size_t i = 0; i < buttons.sampleCount(); ++i) {
      TapSample smp = buttons.sampleAt(i);
      JsonObject o = arr.add<JsonObject>();
      o["seq"] = smp.seq;
      o["hold_ms"] = smp.holdMs;
      o["gap_ms"] = smp.gapMs;
    }
    String out;
    serializeJson(doc, out);
    server.send(200, "application/json", out);
  });

  server.on("/api/event", HTTP_GET, []() {
    const GestureEvent& ev = buttons.lastEvent();
    JsonDocument doc;
    doc["seq"] = ev.seq;
    doc["label"] = ev.label;
    doc["action"] = ev.action;
    doc["decide_ms"] = ev.decideMs;
    doc["gap_ms"] = ev.gapMs;
    doc["hold_ms"] = ev.holdMs;
    doc["training"] = buttons.trainingMode;
    doc["sample_count"] = buttons.sampleCount();
    String out;
    serializeJson(doc, out);
    server.send(200, "application/json", out);
  });

  server.on("/api/config", HTTP_POST, []() {
    JsonDocument body;
    if (deserializeJson(body, server.arg("plain")) == DeserializationError::Ok) {
      if (body["mode"].is<const char*>()) {
        if constexpr (PIN_BTN2 < 0) {
          buttons.mode = ButtonLayoutMode::ONE_BUTTON;
        } else {
          const char* m = body["mode"];
          buttons.mode = (strcmp(m, "one_button") == 0) ? ButtonLayoutMode::ONE_BUTTON : ButtonLayoutMode::TWO_BUTTON;
        }
        prefs.putUChar("mode", static_cast<uint8_t>(buttons.mode));
      }
      if (body["multi_tap_ms"].is<uint32_t>()) {
        uint32_t v = constrain(body["multi_tap_ms"].as<uint32_t>(), 100UL, 650UL);
        buttons.multiTapMs = v;
        prefs.putULong("multi_tap", v);
      }
      if (body["long_press_ms"].is<uint32_t>()) {
        uint32_t v = constrain(body["long_press_ms"].as<uint32_t>(), 250UL, 1500UL);
        buttons.longPressMs = v;
        prefs.putULong("long_ms", v);
      }
      if (body["sleep_min"].is<uint16_t>()) {
        uint16_t m = constrain(body["sleep_min"].as<uint16_t>(), static_cast<uint16_t>(2), static_cast<uint16_t>(60));
        gSleepMin = m;
        gSleepTimeoutMs = static_cast<uint32_t>(gSleepMin) * 60UL * 1000UL;
        prefs.putUShort("sleep_min", gSleepMin);
      }
      if (body["mic_gain"].is<uint8_t>()) {
        gMicGain = constrain(body["mic_gain"].as<uint8_t>(), static_cast<uint8_t>(2), static_cast<uint8_t>(12));
        prefs.putUChar("mic_gain", gMicGain);
      }
      if (body["ptt_mode"].is<const char*>()) {
        const char* pm = body["ptt_mode"];
        gPttTrueMode = (strcmp(pm, "vad_latch") != 0 && strcmp(pm, "0") != 0 && strcmp(pm, "false") != 0);
        prefs.putBool("ptt_true", gPttTrueMode);
      }
      if (body["ptt_tail_ms"].is<uint16_t>()) {
        gPttTailMs = constrain(body["ptt_tail_ms"].as<uint16_t>(), static_cast<uint16_t>(50), static_cast<uint16_t>(400));
        prefs.putUShort("ptt_tail", gPttTailMs);
      }
      if (body["haptic_enabled"].is<bool>()) {
        gHapticEnabled = body["haptic_enabled"].as<bool>();
        haptic.setEnabled(gHapticEnabled);
        prefs.putBool("haptic_en", gHapticEnabled);
      }
      if (body["haptic_ms"].is<uint16_t>()) {
        gHapticMs = constrain(body["haptic_ms"].as<uint16_t>(), static_cast<uint16_t>(40), static_cast<uint16_t>(300));
        haptic.setBaseMs(gHapticMs);
        prefs.putUShort("hap_ms", gHapticMs);
      }
      if (body["transport"].is<const char*>()) {
        gTransportMode = normalizeTransportMode(body["transport"].as<const char*>());
        prefs.putString("transport", gTransportMode);
      }
      if (body["rx_mac"].is<const char*>()) {
        espnow.setRxMacString(prefs, body["rx_mac"].as<const char*>());
      }
      if (body["clear_rx_mac"] | false) {
        espnow.clearRxMac(prefs);
      }
    }
    gLastActivityMs = millis();
    server.send(200, "application/json", "{\"ok\":true}");
  });

  server.on("/api/train", HTTP_POST, []() {
    JsonDocument body;
    if (deserializeJson(body, server.arg("plain")) == DeserializationError::Ok) {
      if (body["clear"] | false) {
        buttons.clearSamples();
      }
      if (body["enabled"].is<bool>()) {
        buttons.trainingMode = body["enabled"].as<bool>();
      }
    }
    gLastActivityMs = millis();
    server.send(200, "application/json", "{\"ok\":true}");
  });

  server.on("/api/test", HTTP_POST, []() {
    JsonDocument body;
    if (deserializeJson(body, server.arg("plain")) != DeserializationError::Ok || !body["action"].is<const char*>()) {
      server.send(400, "application/json", "{\"ok\":false,\"error\":\"missing action\"}");
      return;
    }
    String act = body["action"].as<String>();
    onButtonAction(act.c_str(), 1, "web_test");
    server.send(200, "application/json", "{\"ok\":true}");
  });

  server.on("/api/haptic", HTTP_POST, []() {
    JsonDocument body;
    if (deserializeJson(body, server.arg("plain")) != DeserializationError::Ok) {
      haptic.play(HapticPattern::TICK);
    } else if (body["pattern"].is<const char*>()) {
      HapticPattern pat = HapticPattern::TICK;
      if (!HapticDriver::parsePattern(body["pattern"].as<const char*>(), pat)) {
        server.send(400, "application/json", "{\"ok\":false,\"error\":\"unknown pattern\"}");
        return;
      }
      uint16_t ov = body["ms"].is<uint16_t>() ? body["ms"].as<uint16_t>() : 0;
      haptic.play(pat, ov);
    } else if (body["ms"].is<uint16_t>()) {
      haptic.pulse(body["ms"].as<uint16_t>());
    } else {
      haptic.play(HapticPattern::TICK);
    }
    gLastActivityMs = millis();
    server.send(200, "application/json", "{\"ok\":true}");
  });

  server.on("/api/batt-reset", HTTP_POST, []() {
    gBaseAwakeSec = 0;
    gLastSavedAwakeSec = millis() / 1000UL;
    prefs.putULong("awake_s", 0);
    server.send(200, "application/json", "{\"ok\":true}");
  });

  server.on("/api/reboot", HTTP_POST, []() {
    diagLog(gDiag, "web reboot");
    saveAwakeCounter();
    server.send(200, "application/json", "{\"ok\":true}");
    delay(200);
    ESP.restart();
  });

  server.on("/api/sleep", HTTP_POST, []() {
    server.send(200, "application/json", "{\"ok\":true}");
    delay(200);
    enterDeepSleep("api_sleep");
  });

  server.on("/api/mic/level", HTTP_GET, []() {
    float gain = server.hasArg("gain") ? constrain(server.arg("gain").toFloat(), 1.0f, 16.0f) : static_cast<float>(gMicGain);
    MicLevelReport rep;
    bool ok = mic.sampleLevel(rep, gain, 40);
    gLastActivityMs = millis();

    JsonDocument doc;
    doc["ok"] = ok;
    doc["ready"] = mic.isReady();
    doc["rms_dbfs"] = roundf(rep.rmsDbfs * 10.0f) / 10.0f;
    doc["peak_dbfs"] = roundf(rep.peakDbfs * 10.0f) / 10.0f;
    doc["peak_pct"] = rep.peakPct;
    doc["nonzero_pct"] = rep.nonzeroPct;
    doc["raw_sample"] = rep.rawSample;
    doc["status"] = rep.status;
    JsonObject pins = doc["pins"].to<JsonObject>();
    pins["sck"] = PIN_MIC_SCK;
    pins["ws"] = PIN_MIC_WS;
    pins["sd"] = PIN_MIC_SD;
    String out;
    serializeJson(doc, out);
    server.send(ok ? 200 : 503, "application/json", out);
  });

  server.on("/api/mic/stereo-level", HTTP_GET, []() {
    float gain = server.hasArg("gain") ? constrain(server.arg("gain").toFloat(), 1.0f, 16.0f) : static_cast<float>(gMicGain);
    StereoMicLevelReport rep;
    bool ok = mic.sampleStereoLevel(rep, gain, 60);
    gLastActivityMs = millis();

    JsonDocument doc;
    doc["ok"] = ok;
    doc["ready"] = mic.isReady();
    doc["left_ok"] = rep.leftOk;
    doc["right_ok"] = rep.rightOk;
    doc["left_rms_dbfs"] = roundf(rep.leftRmsDbfs * 10.0f) / 10.0f;
    doc["right_rms_dbfs"] = roundf(rep.rightRmsDbfs * 10.0f) / 10.0f;
    doc["left_peak_dbfs"] = roundf(rep.leftPeakDbfs * 10.0f) / 10.0f;
    doc["right_peak_dbfs"] = roundf(rep.rightPeakDbfs * 10.0f) / 10.0f;
    doc["delta_db"] = roundf(rep.deltaDb * 10.0f) / 10.0f;
    doc["left_nonzero_pct"] = rep.leftNonzeroPct;
    doc["right_nonzero_pct"] = rep.rightNonzeroPct;
    doc["status"] = rep.status;
    String out;
    serializeJson(doc, out);
    server.send(ok ? 200 : 503, "application/json", out);
  });

  server.on("/api/mic/record", HTTP_GET, []() {
    gLastActivityMs = millis();
    if (!mic.isReady()) {
      server.send(503, "application/json", "{\"ok\":false,\"error\":\"mic_not_ready\"}");
      return;
    }
    bool stereo = server.hasArg("ch") && (server.arg("ch").toInt() == 2);
    long maxSec = stereo ? 15L : 6L;
    uint8_t sec = server.hasArg("sec") ? static_cast<uint8_t>(constrain(server.arg("sec").toInt(), 1L, maxSec)) : (stereo ? 5 : 3);
    float gain = server.hasArg("gain") ? constrain(server.arg("gain").toFloat(), 1.0f, 16.0f) : static_cast<float>(gMicGain);
    bool ptt = server.hasArg("ptt") && (server.arg("ptt").toInt() == 1);
    uint16_t tailMs = server.hasArg("tail_ms") ? static_cast<uint16_t>(constrain(server.arg("tail_ms").toInt(), 50L, 400L)) : gPttTailMs;
    setVoiceWifiBoost(true);
    WiFiClient client = server.client();
    uint32_t samplesSent = 0;
    if (stereo) {
      mic.streamStereoWav(client, sec, gain, &samplesSent, ptt ? PIN_BTN1 : -1, ptt ? tailMs : 0);
    } else {
      mic.streamWav(client, sec, gain, &samplesSent, ptt ? PIN_BTN1 : -1, ptt ? tailMs : 0);
    }
    setVoiceWifiBoost(false);
    gVoiceBoostUntilMs = 0;
    diagLog(gDiag, "mic %s %.2fs (%ux) drop=%u", stereo ? "stereo" : "mono", samplesSent / static_cast<float>(MIC_SAMPLE_RATE), static_cast<unsigned>(gain), static_cast<unsigned>(mic.lastRingOverruns()));
    gLastActivityMs = millis();
  });

  server.on(
      "/update",
      HTTP_POST,
      []() {
        server.send(200, "application/json", Update.hasError() ? "{\"ok\":false}" : "{\"ok\":true}");
        delay(250);
        if (!Update.hasError()) ESP.restart();
      },
      []() {
        HTTPUpload& up = server.upload();
        if (up.status == UPLOAD_FILE_START) {
          diagLog(gDiag, "http ota start");
          Update.begin(UPDATE_SIZE_UNKNOWN);
        } else if (up.status == UPLOAD_FILE_WRITE) {
          Update.write(up.buf, up.currentSize);
        } else if (up.status == UPLOAD_FILE_END) {
          if (Update.end(true)) {
            diagLog(gDiag, "http ota ok (%uB)", up.totalSize);
          } else {
            Update.printError(Serial);
          }
        }
      });

  server.begin();
}

void setup() {
  setCpuFrequencyMhz(80);
  Serial.begin(115200);
  if (isDeepSleepWake()) {
    gWakeMask = esp_sleep_get_ext1_wakeup_status();
    if (gWakeMask == 0) {
      gWakeMask = esp_sleep_get_gpio_wakeup_status();
    }
  }
  for (gpio_num_t g : {
           static_cast<gpio_num_t>(PIN_MIC_SCK),
           static_cast<gpio_num_t>(PIN_BTN1),
           static_cast<gpio_num_t>(PIN_BATT_ADC),
           static_cast<gpio_num_t>(PIN_RF_SW_PWR),
           GPIO_NUM_4,
           GPIO_NUM_5,
           GPIO_NUM_6,
           GPIO_NUM_7}) {
    rtc_gpio_hold_dis(g);
    gpio_hold_dis(g);
    rtc_gpio_deinit(g);
  }
  for (int p : {PIN_LED, PIN_RF_SW_CFG, PIN_MIC_WS, PIN_MIC_SD, PIN_MIC_PWR, PIN_HAPTIC}) {
    const gpio_num_t g = static_cast<gpio_num_t>(p);
    gpio_sleep_sel_dis(g);
    gpio_sleep_set_pull_mode(g, GPIO_FLOATING);
  }

  pinMode(PIN_LED, OUTPUT);
  digitalWrite(PIN_LED, HIGH);
  pinMode(PIN_BTN1, INPUT_PULLUP);
  if (gWakeMask != 0) {
    gWakeIsrPinLow = (digitalRead(PIN_BTN1) == LOW);
    gWakeLastEdgeUs = 0;  // Wake press began at t=0 (>45ms ago), never mask 45..60ms releases
    if (!gWakeIsrPinLow) {
      gWakeFirstReleaseMs = max<uint32_t>(1UL, millis());
      gWakeLastReleaseMs = gWakeFirstReleaseMs;
      gWakePreTapCount = 1;
    } else {
      gWakeFirstReleaseMs = 0;
      gWakeLastReleaseMs = 0;
      gWakePreTapCount = 0;
    }
    attachInterrupt(digitalPinToInterrupt(PIN_BTN1), onWakeBtnIsr, CHANGE);
  }

  // Sample A0 at rest BEFORE any Wi-Fi / ESP-NOW radio TX sag
  {
    int bPct = 100;
    float bV = -1.0f;
    const char* bSrc = "estimate";
    readBatteryTelemetry(bPct, bV, bSrc);
    gWakeBattValid = (strcmp(bSrc, "adc_a0") == 0);
    gWakeBattMv = (bV > 0.1f) ? static_cast<uint16_t>(roundf(bV * 1000.0f)) : 0U;
  }

  prefs.begin("armory_btn", false);
  gBaseAwakeSec = prefs.getULong("awake_s", 0);
  gSleepMin = constrain(prefs.getUShort("sleep_min", DEFAULT_SLEEP_MIN), static_cast<uint16_t>(2), static_cast<uint16_t>(60));
  gSleepTimeoutMs = static_cast<uint32_t>(gSleepMin) * 60UL * 1000UL;
  buttons.multiTapMs = constrain(prefs.getULong("multi_tap", MULTI_TAP_WINDOW_MS), 100UL, 650UL);
  if (prefs.getUChar("long_mig", 0) < 1) {
    prefs.putULong("long_ms", LONG_PRESS_MS);
    prefs.putUChar("long_mig", 1);
  }
  buttons.longPressMs = constrain(prefs.getULong("long_ms", LONG_PRESS_MS), 250UL, 1500UL);
  buttons.trainingMode = false;
  uint8_t savedMode = prefs.getUChar("mode", static_cast<uint8_t>(DEFAULT_LAYOUT_MODE));
  buttons.mode = (PIN_BTN2 < 0 || savedMode == 1) ? ButtonLayoutMode::ONE_BUTTON : ButtonLayoutMode::TWO_BUTTON;
  gMicGain = constrain(prefs.getUChar("mic_gain", DEFAULT_MIC_GAIN), static_cast<uint8_t>(2), static_cast<uint8_t>(12));
  gPttTrueMode = prefs.getBool("ptt_true", true);
  gPttTailMs = constrain(prefs.getUShort("ptt_tail", DEFAULT_PTT_TAIL_MS), static_cast<uint16_t>(50), static_cast<uint16_t>(400));
  gHapticEnabled = prefs.getBool("haptic_en", true);
  if (prefs.getUChar("hap_mig", 0) < 1) {
    const uint16_t oldHap = prefs.getUShort("hap_ms", DEFAULT_HAPTIC_MS);
    if (oldHap <= 120) {
      prefs.putUShort("hap_ms", DEFAULT_HAPTIC_MS);
    }
    prefs.putUChar("hap_mig", 1);
  }
  gHapticMs = constrain(prefs.getUShort("hap_ms", DEFAULT_HAPTIC_MS), static_cast<uint16_t>(40), static_cast<uint16_t>(300));
  haptic.init(PIN_HAPTIC, gHapticEnabled);
  haptic.setBaseMs(gHapticMs);
  gTransportMode = normalizeTransportMode(prefs.getString("transport", "wifi").c_str());
  espnow.loadSavedRxMac(prefs);

  // Hardware Wi-Fi/OTA override: hold button for >= 1.5s across external RESET or power-on
  const esp_reset_reason_t rst = esp_reset_reason();
  if ((rst == ESP_RST_EXT || rst == ESP_RST_POWERON) && digitalRead(PIN_BTN1) == LOW) {
    uint32_t hold0 = millis();
    while (digitalRead(PIN_BTN1) == LOW && (millis() - hold0) < 1500UL) {
      delay(10);
    }
    if (digitalRead(PIN_BTN1) == LOW) {
      gForceWifiOtaNextBoot = true;
      blinkLed(2, 60, 60);
    }
  }

  const bool forcedWifi = gForceWifiOtaNextBoot;
  gForceWifiOtaNextBoot = false;
  gUseEspNow = (gTransportMode != "wifi") && !usb_serial_jtag_is_connected() && !forcedWifi;
  gHotMicMode = gUseEspNow && (gTransportMode == "espnow_hot");

  selectCeramicAntenna(true);
  gDiag.lastWifiMs = 0;

  if (gUseEspNow) {
    if (gDiag.magic != RTC_DIAG_MAGIC) {
      memset(&gDiag, 0, sizeof(gDiag));
      gDiag.magic = RTC_DIAG_MAGIC;
    }
    gDiag.bootCount++;
    gDiag.lastResetReason = static_cast<int32_t>(rst);
    gDiag.consecutivePanics = 0;

    if (!espnow.begin(prefs)) {
      diagLog(gDiag, "espnow init FAIL -> wifi fallback");
      gUseEspNow = false;
      gHotMicMode = false;
    } else {
      gDiag.lastReadyMs = millis();
      setMicPower(true);
      if (mic.begin(isDualMicPod())) {
        if (digitalRead(PIN_BTN1) == LOW || gHotMicMode) {
          mic.prewarm();
        }
        diagLog(gDiag, "espnow %s (ch=%u) + mic OK", gHotMicMode ? "hot" : "ptt", static_cast<unsigned>(ESPNOW_CHANNEL));
      } else {
        diagLog(gDiag, "espnow ready + mic FAIL");
      }
      if (gWakeMask != 0) {
        detachInterrupt(digitalPinToInterrupt(PIN_BTN1));
      }
      buttons.begin(onButtonAction);
      gLastBtnTouchSeenMs = buttons.lastTouchMs();
      gLastActivityMs = millis();
      gEspNowLastHeartbeatMs = gLastActivityMs;
      gEspNowLastPairPingMs = 0;
      gEspNowUnpairedSinceMs = espnow.hasRxMac() ? 0 : gLastActivityMs;
      gEspNowBootSent = false;
      if (gWakeMask != 0) {
        buttons.dispatchWakePress(
            gWakeMask,
            WAKE_BOOT_COMP_MS,
            []() { mic.pumpWarmup(); },
            gWakeFirstReleaseMs,
            gWakePreTapCount,
            gWakeLastReleaseMs);
        gEspNowBootSent = true;
      } else if (gHotMicMode) {
        sendEspNowTelemetry(ACT_BOOT, false);
        gEspNowBootSent = true;
      }
      return;
    }
  }

  gSafeRescueMode = initBatteryFastBoot(WIFI_SSID, WIFI_PASS, podMdnsHostname(), &gRtcWifi, gDiag);

  setupHttp();
  gDiag.lastReadyMs = millis();

  if (!gSafeRescueMode) {
    setMicPower(true);
    if (mic.begin(isDualMicPod())) {
      diagLog(gDiag, "mic i2s ready (D2/D3/D4)");
    } else {
      diagLog(gDiag, "mic i2s init FAIL");
    }
    if (gWakeMask != 0) {
      detachInterrupt(digitalPinToInterrupt(PIN_BTN1));
    }
    buttons.begin(onButtonAction);
    gLastBtnTouchSeenMs = buttons.lastTouchMs();
  } else {
    if (gWakeMask != 0) {
      detachInterrupt(digitalPinToInterrupt(PIN_BTN1));
    }
    diagLog(gDiag, "SAFE_RESCUE active (HTTP /update + OTA open)");
  }

  gLastActivityMs = millis();
  if (WiFi.status() == WL_CONNECTED) {
    onWifiAssociated(millis());
  }

  if (!gSafeRescueMode && gWakeMask != 0) {
    buttons.dispatchWakePress(
        gWakeMask,
        WAKE_BOOT_COMP_MS,
        []() { mic.pumpWarmup(); },
        gWakeFirstReleaseMs,
        gWakePreTapCount,
        gWakeLastReleaseMs);
  }
}

static void pumpHotMicEspNow(uint32_t now) {
  static int16_t sHotPcm[ESPNOW_AUDIO_SAMPLES];
  static size_t sHotPos = 0;
  static uint16_t sHotSeq = 0;
  static ImaAdpcmState sHotAdpcm = {};
  static uint8_t sVoiceRun = 0;

  if (!gHotMicMode) {
    sHotPos = 0;
    sVoiceRun = 0;
    return;
  }
  if (!espnow.hasRxMac()) {
    if (gEspNowUnpairedSinceMs == 0) gEspNowUnpairedSinceMs = now;
    if (now - gEspNowLastPairPingMs >= 2000UL) {
      gEspNowLastPairPingMs = now;
      sendEspNowTelemetry(ACT_PING, false);
    }
    if ((now - gEspNowUnpairedSinceMs) >= 120000UL) {
      enterDeepSleep("espnow_no_rx");
    }
    return;
  }
  gEspNowUnpairedSinceMs = 0;
  if (!mic.isReady()) return;

  const size_t got = mic.readPcmAvailable(sHotPcm + sHotPos, ESPNOW_AUDIO_SAMPLES - sHotPos, static_cast<float>(gMicGain));
  if (got == 0) return;
  sHotPos += got;
  if (sHotPos < ESPNOW_AUDIO_SAMPLES) return;

  uint64_t sumSq = 0;
  for (size_t i = 0; i < ESPNOW_AUDIO_SAMPLES; ++i) {
    const int32_t v = sHotPcm[i];
    sumSq += static_cast<uint64_t>(v * v);
  }
  const float rms = sqrtf(static_cast<float>(sumSq) / static_cast<float>(ESPNOW_AUDIO_SAMPLES));
  if (rms > 2000.0f) {
    if (sVoiceRun < 20) sVoiceRun++;
    if (sVoiceRun >= 6) {
      gLastActivityMs = now;
    }
  } else {
    sVoiceRun = 0;
  }

  EspNowAudioPkt apkt = {};
  apkt.magic = ESPNOW_MAGIC;
  apkt.type = PKT_AUDIO;
  apkt.stream_id = ESPNOW_HOT_STREAM_ID;
  apkt.chunk_seq = sHotSeq++;
  int16_t blkPred = 0;
  uint8_t blkIdx = 0;
  apkt.n_bytes = static_cast<uint8_t>(
      imaAdpcmEncodeBlock(sHotPcm, ESPNOW_AUDIO_SAMPLES, apkt.data, blkPred, blkIdx, sHotAdpcm));
  apkt.pred = blkPred;
  apkt.step_idx = blkIdx;
  espnow.sendAudioChunk(apkt, true);
  sHotPos = 0;
}

void loop() {
  const uint32_t now = millis();
  haptic.update(now);

  if (gUseEspNow) {
    espnow.syncLearnedMac();
    if (espnow.consumePendingOta()) {
      saveAwakeCounter();
      gForceWifiOtaNextBoot = true;
      delay(20);
      ESP.restart();
      return;
    }
    if (espnow.consumePendingSleep()) {
      enterDeepSleep("espnow_cmd");
      return;
    }
    uint8_t nextMode = MODE_UNCHANGED;
    if (espnow.consumePendingMode(nextMode)) {
      applyRemoteModeCommand(nextMode);
    }

    if (!gHotMicMode) {
      mic.tickIdle(now);
    }
    mic.pumpWarmup();
    if (buttons.mode == ButtonLayoutMode::ONE_BUTTON && buttons.activeHoldMs(now) >= 180UL) {
      mic.prewarm();
    }
    buttons.update(now);
    const uint32_t nowEnd = millis();
    if (buttons.lastTouchMs() != gLastBtnTouchSeenMs) {
      gLastBtnTouchSeenMs = buttons.lastTouchMs();
      gLastActivityMs = nowEnd;
    }

    if (gHotMicMode) {
      if (!gEspNowBootSent && nowEnd >= 250UL) {
        gEspNowBootSent = true;
        sendEspNowTelemetry(ACT_BOOT, false);
      }
      pumpHotMicEspNow(nowEnd);
      if ((nowEnd / 1000UL) - gLastSavedAwakeSec >= AWAKE_NVS_SAVE_INTERVAL_SEC) {
        saveAwakeCounter();
      }
      if ((nowEnd - gEspNowLastHeartbeatMs) >= TELEMETRY_HEARTBEAT_MS) {
        gEspNowLastHeartbeatMs = nowEnd;
        sendEspNowTelemetry(ACT_HEARTBEAT, true);
      }
    }

    if (usb_serial_jtag_is_connected()) {
      saveAwakeCounter();
      ESP.restart();
    }
    const uint32_t idleLimit = gHotMicMode ? gSleepTimeoutMs : ESPNOW_IDLE_SLEEP_MS;
    if (nowEnd >= gLastActivityMs && (nowEnd - gLastActivityMs) >= idleLimit) {
      enterDeepSleep(gHotMicMode ? "idle_timeout" : "espnow_idle");
    }
    delay(gHotMicMode ? 1 : 4);
    return;
  }
  if (gWasConnected) {
    ArduinoOTA.handle();
  }
  server.handleClient();
  maintainWifiHealth(now);

  if (!gSafeRescueMode) {
    mic.tickIdle(now);
    mic.pumpWarmup();
    if (buttons.mode == ButtonLayoutMode::ONE_BUTTON && buttons.activeHoldMs(now) >= 180UL) {
      mic.prewarm();
    }
    if (gWifiBoostActive && now >= gVoiceBoostUntilMs) {
      mic.stopRingCapture();
      setVoiceWifiBoost(false);
      gVoiceBoostUntilMs = 0;
    }
    buttons.update(now);
    const uint32_t nowEnd = millis();
    if (buttons.lastTouchMs() != gLastBtnTouchSeenMs) {
      gLastBtnTouchSeenMs = buttons.lastTouchMs();
      gLastActivityMs = nowEnd;
    }
    if (buttons.lastEvent().seq != gLastEventSeqSeen) {
      gLastEventSeqSeen = buttons.lastEvent().seq;
      gLastActivityMs = nowEnd;
      if (buttons.trainingMode) {
        digitalWrite(PIN_LED, LOW);
        delay(18);
        digitalWrite(PIN_LED, HIGH);
      }
    }

    if (!gPanicClearedThisBoot && nowEnd >= 15000UL) {
      gPanicClearedThisBoot = true;
      gDiag.consecutivePanics = 0;
    }

    if ((nowEnd / 1000UL) - gLastSavedAwakeSec >= AWAKE_NVS_SAVE_INTERVAL_SEC) {
      saveAwakeCounter();
    }

    if (usb_serial_jtag_is_connected()) {
      gLastActivityMs = nowEnd;
    }

    if (gWasConnected && WiFi.status() == WL_CONNECTED) {
      if (
          !gBootTelemetrySent
          && nowEnd >= 1500UL
          && (nowEnd - gWifiConnectedAtMs) >= BOOT_TELEM_SETTLE_MS
          && (gBootTelemetryAttempts == 0 || (nowEnd - gLastBootTelemTryMs) >= BOOT_TELEM_RETRY_MS)
      ) {
        gLastBootTelemTryMs = nowEnd;
        gBootTelemetryAttempts++;
        gLastUsbPlugged = usb_serial_jtag_is_connected();
        if (sendClickerTelemetry("boot") || gBootTelemetryAttempts >= BOOT_TELEM_MAX_TRIES) {
          gBootTelemetrySent = true;
          gLastTelemetryMs = nowEnd;
        }
      } else if (gBootTelemetrySent) {
        const bool curUsb = usb_serial_jtag_is_connected();
        if (curUsb != gLastUsbPlugged) {
          if (gUsbChangeSeenMs == 0) {
            gUsbChangeSeenMs = nowEnd;
          } else if ((nowEnd - gUsbChangeSeenMs) >= 2000UL) {
            gLastUsbPlugged = curUsb;
            gUsbChangeSeenMs = 0;
            gLastTelemetryMs = nowEnd;
            sendClickerTelemetry(curUsb ? "usb_plug" : "usb_unplug");
          }
        } else {
          gUsbChangeSeenMs = 0;
        }
        if ((nowEnd - gLastTelemetryMs) >= TELEMETRY_HEARTBEAT_MS) {
          gLastTelemetryMs = nowEnd;
          sendClickerTelemetry("heartbeat");
        }
      }
    }

    if (nowEnd >= gLastActivityMs && (nowEnd - gLastActivityMs) >= gSleepTimeoutMs) {
      enterDeepSleep("idle_timeout");
    }
  } else if (!usb_serial_jtag_is_connected() && now >= 900000UL) {
    enterDeepSleep("safe_rescue_timeout");
  }
  delay(5);
}
