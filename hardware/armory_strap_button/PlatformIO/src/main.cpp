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
#include "web_ui.h"

WebServer server(80);
Preferences prefs;
ButtonEngine buttons;
MicI2S mic;
WiFiUDP keepaliveUdp;

static uint64_t gWakeMask = 0;
static bool gSafeRescueMode = false;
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
static uint32_t gTriggersSent = 0;
static String gLastAction = "none";
static uint32_t gBaseAwakeSec = 0;
static uint32_t gLastSavedAwakeSec = 0;
static uint16_t gSleepMin = DEFAULT_SLEEP_MIN;
static uint32_t gSleepTimeoutMs = WORKOUT_AWAKE_MS;
static uint8_t gMicGain = DEFAULT_MIC_GAIN;
static bool gBootTelemetrySent = false;
static uint32_t gLastTelemetryMs = 0;
static bool gLastUsbPlugged = false;
static uint32_t gUsbChangeSeenMs = 0;
static uint32_t gVoiceBoostUntilMs = 0;
static bool gWifiBoostActive = false;

static void enterDeepSleep(const char* reason = "idle_timeout");

RTC_DATA_ATTR static RtcWifiCache gRtcWifi = {};
RTC_DATA_ATTR static RtcBootDiag  gDiag = {};

static void saveAwakeCounter() {
  const uint32_t total = gBaseAwakeSec + (millis() / 1000UL);
  prefs.putULong("awake_s", total);
  gLastSavedAwakeSec = millis() / 1000UL;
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
  pinMode(PIN_RF_SW_PWR, OUTPUT);
  pinMode(PIN_RF_SW_CFG, OUTPUT);
  if (enable) {
    digitalWrite(PIN_RF_SW_PWR, LOW);
    digitalWrite(PIN_RF_SW_CFG, LOW);
  } else {
    digitalWrite(PIN_RF_SW_PWR, HIGH);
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
    WiFi.setSleep(on ? WIFI_PS_NONE : WIFI_PS_MIN_MODEM);
  }
  digitalWrite(PIN_LED, on ? LOW : HIGH);
}

static void onWifiAssociated(uint32_t now) {
  gWasConnected = true;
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
  if (MDNS.begin(MDNS_HOSTNAME)) MDNS.addService("http", "tcp", 80);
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
  doc["rev"] = FW_REVISION;
}

static void sendClickerTelemetry(const char* eventName, const char* note = nullptr) {
  if (WiFi.status() != WL_CONNECTED) return;
  int battPct = 100;
  float battV = -1.0f;
  const char* battSrc = "estimate";
  readBatteryTelemetry(battPct, battV, battSrc);

  HTTPClient http;
  http.setTimeout(1200);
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
}

static void onButtonAction(const char* action, uint8_t btnId, const char* gesture) {
  gLastActivityMs = millis();
  gLastAction = String(action) + ":" + String(gesture);
  diagLog(gDiag, "btn%u:%s -> %s", btnId, gesture, action);

  const bool isVoice = (strcmp(action, "voice") == 0);
  if (isVoice) {
    setVoiceWifiBoost(true);
    gVoiceBoostUntilMs = millis() + 6500UL;
    mic.prewarm();
  }

  // If waking from sleep or reconnecting, finish association (automatic DHCP fallback at 2.5s)
  uint32_t waitStart = millis();
  while (WiFi.status() != WL_CONNECTED && (millis() - waitStart) < WIFI_CONNECT_TIMEOUT_MS) {
    if (!gRtcFallbackDone && (millis() - waitStart) >= 2500UL) {
      gRtcFallbackDone = true;
      gRtcWifi.magic = 0;
      WiFi.disconnect(true);
      WiFi.config(INADDR_NONE, INADDR_NONE, INADDR_NONE);
      WiFi.begin(WIFI_SSID, WIFI_PASS);
      diagLog(gDiag, "wifi dhcp fallback");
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
    doc["mic_ip"] = WiFi.localIP().toString();
    doc["mic_url"] = String("http://") + WiFi.localIP().toString() + "/api/mic/record?sec=5&gain=" + String(gMicGain);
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
        setVoiceWifiBoost(false);
        gVoiceBoostUntilMs = 0;
      }
      diagLog(gDiag, "post FAIL (%d)", code);
      blinkLed(4, 25, 30);
    }
  } else {
    if (isVoice) {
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
    WiFi.begin(WIFI_SSID, WIFI_PASS);
    return;
  }
  if (!gWasConnected && !gRtcFallbackDone && now >= 2500UL) {
    gRtcFallbackDone = true;
    gRtcWifi.magic = 0;
    WiFi.disconnect(true);
    WiFi.config(INADDR_NONE, INADDR_NONE, INADDR_NONE);
    WiFi.begin(WIFI_SSID, WIFI_PASS);
    return;
  }
  if (gWifiLostSinceMs == 0) gWifiLostSinceMs = now;
  if (now - gLastRetryMs >= 15000UL) {
    gLastRetryMs = now;
    WiFi.disconnect(false);
    WiFi.begin(WIFI_SSID, WIFI_PASS);
  }
  if (now - gWifiLostSinceMs >= 90000UL) {
    if (!usb_serial_jtag_is_connected()) {
      diagLog(gDiag, "wifi 90s offline -> deep sleep");
      enterDeepSleep("wifi_offline");
    }
    diagLog(gDiag, "wifi 90s offline -> sw reboot");
    saveAwakeCounter();
    ESP.restart();
  }
}

static void enterDeepSleep(const char* reason) {
  gDiag.sleepCount++;
  diagLog(gDiag, "enter_sleep idle=%lus", static_cast<unsigned long>(gSleepTimeoutMs / 1000UL));
  saveAwakeCounter();
  prefs.putString("last_evt", gDiag.logLines[(gDiag.logHead + DIAG_LOG_CAP - 1) % DIAG_LOG_CAP]);
  sendClickerTelemetry("sleep", reason);

  // Wait up to 2s if switch is held LOW so release does not spuriously wake
  uint32_t waitRel = millis();
  while (digitalRead(PIN_BTN1) == LOW && (millis() - waitRel) < 2000UL) {
    delay(10);
  }

  // Tear down servers + I2S mic + Wi-Fi PHY cleanly BEFORE turning off antenna switch or calling esp_deep_sleep_start()
  setVoiceWifiBoost(false);
  mic.end();
  server.stop();
  MDNS.end();
  WiFi.disconnect(true, false);
  WiFi.mode(WIFI_OFF);
  delay(35);

  // Cleanly release/hold peripheral pads so external 3V3 parts (INMP441, RF switch, divider) draw ~uA in sleep
  digitalWrite(PIN_LED, HIGH);
  gpio_reset_pin(static_cast<gpio_num_t>(PIN_LED));
  selectCeramicAntenna(false);
  gpio_reset_pin(static_cast<gpio_num_t>(PIN_RF_SW_PWR));
  gpio_reset_pin(static_cast<gpio_num_t>(PIN_RF_SW_CFG));

  pinMode(PIN_MIC_SCK, OUTPUT);
  digitalWrite(PIN_MIC_SCK, LOW);
  gpio_hold_en(static_cast<gpio_num_t>(PIN_MIC_SCK));
  gpio_reset_pin(static_cast<gpio_num_t>(PIN_MIC_WS));
  gpio_reset_pin(static_cast<gpio_num_t>(PIN_MIC_SD));

  rtc_gpio_isolate(static_cast<gpio_num_t>(PIN_BATT_ADC));

  gpio_set_direction(static_cast<gpio_num_t>(PIN_BTN1), GPIO_MODE_INPUT);
  gpio_pulldown_dis(static_cast<gpio_num_t>(PIN_BTN1));
  gpio_pullup_en(static_cast<gpio_num_t>(PIN_BTN1));
  gpio_sleep_set_pull_mode(static_cast<gpio_num_t>(PIN_BTN1), GPIO_PULLUP_ONLY);

  uint64_t mask = (1ULL << PIN_BTN1);
  if constexpr (PIN_BTN2 >= 0) {
    gpio_set_direction(static_cast<gpio_num_t>(PIN_BTN2), GPIO_MODE_INPUT);
    gpio_pulldown_dis(static_cast<gpio_num_t>(PIN_BTN2));
    gpio_pullup_en(static_cast<gpio_num_t>(PIN_BTN2));
    gpio_sleep_set_pull_mode(static_cast<gpio_num_t>(PIN_BTN2), GPIO_PULLUP_ONLY);
    mask |= (1ULL << PIN_BTN2);
  }
  esp_deep_sleep_enable_gpio_wakeup(mask, ESP_GPIO_WAKEUP_GPIO_LOW);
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
    doc["wifi_ps"] = "min_modem";
    doc["ip"] = WiFi.localIP().toString();
    doc["mdns"] = String(MDNS_HOSTNAME) + ".local";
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
    doc["mic_ready"] = mic.isReady();
    doc["mic_gain"] = gMicGain;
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
        const char* m = body["mode"];
        buttons.mode = (strcmp(m, "one_button") == 0) ? ButtonLayoutMode::ONE_BUTTON : ButtonLayoutMode::TWO_BUTTON;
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

  server.on("/api/mic/record", HTTP_GET, []() {
    gLastActivityMs = millis();
    if (!mic.isReady()) {
      server.send(503, "application/json", "{\"ok\":false,\"error\":\"mic_not_ready\"}");
      return;
    }
    uint8_t sec = server.hasArg("sec") ? static_cast<uint8_t>(constrain(server.arg("sec").toInt(), 1L, 6L)) : 3;
    float gain = server.hasArg("gain") ? constrain(server.arg("gain").toFloat(), 1.0f, 16.0f) : static_cast<float>(gMicGain);
    setVoiceWifiBoost(true);
    WiFiClient client = server.client();
    uint32_t samplesSent = 0;
    mic.streamWav(client, sec, gain, &samplesSent);
    setVoiceWifiBoost(false);
    gVoiceBoostUntilMs = 0;
    diagLog(gDiag, "mic stream %.2fs (%ux)", samplesSent / static_cast<float>(MIC_SAMPLE_RATE), static_cast<unsigned>(gain));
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
    gWakeMask = esp_sleep_get_gpio_wakeup_status();
  }
  gpio_hold_dis(static_cast<gpio_num_t>(PIN_MIC_SCK));
  rtc_gpio_deinit(static_cast<gpio_num_t>(PIN_BATT_ADC));

  selectCeramicAntenna(true);
  gDiag.lastWifiMs = 0;
  gSafeRescueMode = initBatteryFastBoot(WIFI_SSID, WIFI_PASS, MDNS_HOSTNAME, &gRtcWifi, gDiag);

  pinMode(PIN_LED, OUTPUT);
  digitalWrite(PIN_LED, HIGH);

  prefs.begin("armory_btn", false);
  gBaseAwakeSec = prefs.getULong("awake_s", 0);
  gSleepMin = constrain(prefs.getUShort("sleep_min", DEFAULT_SLEEP_MIN), static_cast<uint16_t>(2), static_cast<uint16_t>(60));
  gSleepTimeoutMs = static_cast<uint32_t>(gSleepMin) * 60UL * 1000UL;
  buttons.multiTapMs = constrain(prefs.getULong("multi_tap", MULTI_TAP_WINDOW_MS), 100UL, 650UL);
  buttons.longPressMs = constrain(prefs.getULong("long_ms", LONG_PRESS_MS), 250UL, 1500UL);
  buttons.trainingMode = false;
  uint8_t savedMode = prefs.getUChar("mode", static_cast<uint8_t>(DEFAULT_LAYOUT_MODE));
  buttons.mode = savedMode == 1 ? ButtonLayoutMode::ONE_BUTTON : ButtonLayoutMode::TWO_BUTTON;
  gMicGain = constrain(prefs.getUChar("mic_gain", DEFAULT_MIC_GAIN), static_cast<uint8_t>(2), static_cast<uint8_t>(12));

  setupHttp();
  gDiag.lastReadyMs = millis();

  if (!gSafeRescueMode) {
    buttons.begin(onButtonAction);
    gLastBtnTouchSeenMs = buttons.lastTouchMs();
    if (mic.begin()) {
      diagLog(gDiag, "mic i2s ready (D2/D3/D4)");
    } else {
      diagLog(gDiag, "mic i2s init FAIL");
    }
  } else {
    diagLog(gDiag, "SAFE_RESCUE active (HTTP /update + OTA open)");
  }

  gLastActivityMs = millis();
  if (WiFi.status() == WL_CONNECTED) {
    onWifiAssociated(millis());
  }

  if (!gSafeRescueMode && gWakeMask != 0) {
    buttons.dispatchWakePress(gWakeMask);
  }
}

void loop() {
  const uint32_t now = millis();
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

    if ((nowEnd / 1000UL) - gLastSavedAwakeSec >= 60UL) {
      saveAwakeCounter();
    }

    if (usb_serial_jtag_is_connected()) {
      gLastActivityMs = nowEnd;
    }

    if (gWasConnected && WiFi.status() == WL_CONNECTED) {
      if (!gBootTelemetrySent && nowEnd >= 1500UL) {
        gBootTelemetrySent = true;
        gLastUsbPlugged = usb_serial_jtag_is_connected();
        gLastTelemetryMs = nowEnd;
        sendClickerTelemetry("boot");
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
