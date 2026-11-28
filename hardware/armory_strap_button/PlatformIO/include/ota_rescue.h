#pragma once
#include <Arduino.h>
#include <WiFi.h>
#include <ArduinoOTA.h>
#include <esp_sleep.h>
#include <esp_system.h>

constexpr uint32_t RTC_WIFI_MAGIC = 0xA5C61001UL;

struct RtcWifiCache {
  uint32_t magic;
  uint8_t channel;
  uint8_t bssid[6];
  uint32_t ip;
  uint32_t gw;
  uint32_t mask;
  uint32_t dns;
};

inline bool isDeepSleepWake() {
  return esp_reset_reason() == ESP_RST_DEEPSLEEP;
}

inline void initSafeOtaRescue(const char* ssid, const char* password, const char* hostname,
                              uint32_t windowMs = 5000, const RtcWifiCache* rtcCache = nullptr) {
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  if (hostname && hostname[0] != '\0') {
    WiFi.setHostname(hostname);
  }
  WiFi.setAutoReconnect(true);
  WiFi.setSleep(WIFI_PS_MIN_MODEM);  // 3-4x lower awake current (~22 mA) while keeping webpage/OTA live

  esp_reset_reason_t reason = esp_reset_reason();
  if (ssid && ssid[0] != '\0' && strcmp(ssid, "YOUR_WIFI_SSID") != 0) {
    if (reason == ESP_RST_DEEPSLEEP && rtcCache && rtcCache->magic == RTC_WIFI_MAGIC && rtcCache->ip != 0) {
      WiFi.config(IPAddress(rtcCache->ip), IPAddress(rtcCache->gw),
                  IPAddress(rtcCache->mask), IPAddress(rtcCache->dns));
      WiFi.begin(ssid, password, rtcCache->channel, rtcCache->bssid);
    } else {
      WiFi.begin(ssid, password);
    }
  }
  ArduinoOTA.setHostname(hostname);
  ArduinoOTA.begin();

  Serial.printf("[BOOT] Reset Reason: %d\n", static_cast<int>(reason));

  if (reason == ESP_RST_PANIC || reason == ESP_RST_INT_WDT ||
      reason == ESP_RST_TASK_WDT || reason == ESP_RST_WDT) {
    Serial.println("[CRASH GUARD] Panic/WDT detected! Holding in SAFE RESCUE MODE.");
    while (true) {
      ArduinoOTA.handle();
      delay(10);
    }
  }

  // On normal power-on / SW reset, run full 5s pre-peripheral OTA rescue window.
  // On LP-GPIO deep-sleep button wake, proceed immediately so wake press fires ASAP while OTA stays live!
  if (reason != ESP_RST_DEEPSLEEP) {
    Serial.printf("[BOOT] %lu ms pre-peripheral OTA rescue window active...\n", static_cast<unsigned long>(windowMs));
    uint32_t startMs = millis();
    while (millis() - startMs < windowMs) {
      ArduinoOTA.handle();
      delay(10);
    }
  } else {
    Serial.println("[BOOT] Deep-sleep wake -> fast path to dispatch wake click (OTA remains active).");
  }
}
