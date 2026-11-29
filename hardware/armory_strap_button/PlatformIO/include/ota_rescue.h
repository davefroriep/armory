#pragma once
#include <Arduino.h>
#include <WiFi.h>
#include <ArduinoOTA.h>
#include <esp_sleep.h>
#include <esp_system.h>
#include <stdarg.h>
#include <stdio.h>
#include "pins_config.h"

constexpr uint32_t RTC_WIFI_MAGIC = 0xA5C61002UL;
constexpr uint32_t RTC_DIAG_MAGIC = 0xD1A63005UL;
constexpr size_t   DIAG_LOG_CAP   = 8;

struct RtcWifiCache {
  uint32_t magic;
  uint8_t channel;
  uint8_t bssid[6];
  uint32_t ip;
  uint32_t gw;
  uint32_t mask;
  uint32_t dns;
};

struct RtcBootDiag {
  uint32_t magic;
  uint32_t bootCount;
  uint32_t sleepCount;
  uint32_t panicCount;
  uint32_t consecutivePanics;
  int32_t lastResetReason;
  uint32_t lastWifiMs;
  uint32_t lastReadyMs;
  uint32_t lastHttpMs;
  uint8_t logHead;
  uint8_t logCount;
  char logLines[DIAG_LOG_CAP][72];
};

inline bool isDeepSleepWake() {
  return esp_reset_reason() == ESP_RST_DEEPSLEEP;
}

inline const char* resetReasonName(esp_reset_reason_t reason) {
  switch (reason) {
    case ESP_RST_POWERON:   return "POWERON";
    case ESP_RST_EXT:       return "EXT_PIN";
    case ESP_RST_SW:        return "SW_RESET";
    case ESP_RST_PANIC:     return "PANIC";
    case ESP_RST_INT_WDT:   return "INT_WDT";
    case ESP_RST_TASK_WDT:  return "TASK_WDT";
    case ESP_RST_WDT:       return "WDT";
    case ESP_RST_DEEPSLEEP: return "DEEPSLEEP";
    case ESP_RST_BROWNOUT:  return "BROWNOUT";
    case ESP_RST_SDIO:      return "SDIO";
    case ESP_RST_USB:       return "USB";
    case ESP_RST_JTAG:      return "JTAG";
    default:                return "OTHER";
  }
}

inline void diagLog(RtcBootDiag& diag, const char* fmt, ...) {
  if (diag.magic != RTC_DIAG_MAGIC) {
    memset(&diag, 0, sizeof(diag));
    diag.magic = RTC_DIAG_MAGIC;
  }
  char msg[60];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(msg, sizeof(msg), fmt, ap);
  va_end(ap);

  char line[72];
  snprintf(line, sizeof(line), "#%lu@%lums %s",
           static_cast<unsigned long>(diag.bootCount),
           static_cast<unsigned long>(millis()),
           msg);
  snprintf(diag.logLines[diag.logHead], sizeof(diag.logLines[0]), "%s", line);
  diag.logHead = (diag.logHead + 1) % DIAG_LOG_CAP;
  if (diag.logCount < DIAG_LOG_CAP) diag.logCount++;
  Serial.println(line);
}

// Battery fast-boot initializer: ZERO blocking 5s OTA wait.
// Always uses static IP 192.168.1.34 (+ cached BSSID/channel if valid) for instant HTTP & trigger readiness.
// Only flags safeRescue on >=2 consecutive panics; ArduinoOTA + HTTP /update still bind once Wi-Fi connects.
inline bool initBatteryFastBoot(const char* ssid, const char* password, const char* hostname,
                                const RtcWifiCache* rtcCache, RtcBootDiag& diag) {
  if (diag.magic != RTC_DIAG_MAGIC) {
    memset(&diag, 0, sizeof(diag));
    diag.magic = RTC_DIAG_MAGIC;
  }
  diag.bootCount++;

  const esp_reset_reason_t reason = esp_reset_reason();
  diag.lastResetReason = static_cast<int32_t>(reason);
  const bool isPanic = (reason == ESP_RST_PANIC || reason == ESP_RST_INT_WDT ||
                        reason == ESP_RST_TASK_WDT || reason == ESP_RST_WDT);
  if (isPanic) {
    diag.panicCount++;
    diag.consecutivePanics++;
  } else {
    diag.consecutivePanics = 0;
  }

  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  if (hostname && hostname[0] != '\0') {
    WiFi.setHostname(hostname);
  }
  WiFi.setAutoReconnect(true);
  WiFi.setSleep(WIFI_PS_MIN_MODEM);  // ~22 mA active draw while keeping webpage/OTA live

  if (ssid && ssid[0] != '\0' && strcmp(ssid, "YOUR_WIFI_SSID") != 0) {
    if (reason == ESP_RST_DEEPSLEEP && rtcCache && rtcCache->magic == RTC_WIFI_MAGIC && rtcCache->ip != 0) {
      WiFi.config(IPAddress(rtcCache->ip), IPAddress(rtcCache->gw),
                  IPAddress(rtcCache->mask), IPAddress(rtcCache->dns));
      WiFi.begin(ssid, password, rtcCache->channel, rtcCache->bssid);
    } else {
      WiFi.config(IPAddress(STATIC_IP_OCTETS[0], STATIC_IP_OCTETS[1], STATIC_IP_OCTETS[2], STATIC_IP_OCTETS[3]),
                  IPAddress(STATIC_GW_OCTETS[0], STATIC_GW_OCTETS[1], STATIC_GW_OCTETS[2], STATIC_GW_OCTETS[3]),
                  IPAddress(STATIC_MASK_OCTETS[0], STATIC_MASK_OCTETS[1], STATIC_MASK_OCTETS[2], STATIC_MASK_OCTETS[3]),
                  IPAddress(STATIC_DNS_OCTETS[0], STATIC_DNS_OCTETS[1], STATIC_DNS_OCTETS[2], STATIC_DNS_OCTETS[3]));
      WiFi.begin(ssid, password);
    }
  }
  ArduinoOTA.setHostname(hostname);

  const bool safeRescue = (diag.consecutivePanics >= 2);
  diagLog(diag, "boot=%s(%d) panics=%lu rescue=%d",
          resetReasonName(reason), static_cast<int>(reason),
          static_cast<unsigned long>(diag.consecutivePanics), safeRescue ? 1 : 0);
  return safeRescue;
}
