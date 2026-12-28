#pragma once
#include <Arduino.h>
#include <IPAddress.h>
#include <esp_mac.h>

// =============================================================================
// ArmoryClicker Chest Strap Wi-Fi Button Pod (Rev v3.6.4)
// MCU: Seeed Studio XIAO ESP32-C6 (ceramic antenna, LP-GPIO deep-sleep wake)
// =============================================================================

// Host Identity
constexpr const char* DEVICE_NAME   = "ArmoryClicker";
constexpr const char* MDNS_HOSTNAME = "armoryclicker";
constexpr const char* MDNS_HOSTNAME_POD2 = "armoryclicker2";
constexpr const char* FW_REVISION   = "Rev v3.6.4";

// Static IPv4 matching Verizon CR1000A permanent lease (~250ms wake; auto-fallbacks to DHCP at 2.5s)
// Pod #2 (D2 Dual-Mic, base MAC 58:E6:C5:19:A1:EC) routes to .35 so both pods coexist on LAN.
constexpr uint8_t POD2_BASE_MAC[6]       = {0x58, 0xE6, 0xC5, 0x19, 0xA1, 0xEC};
constexpr uint8_t STATIC_IP_OCTETS[4]    = {192, 168, 1, 34};
constexpr uint8_t STATIC_IP_POD2_OCTETS[4] = {192, 168, 1, 35};
constexpr uint8_t STATIC_GW_OCTETS[4]    = {192, 168, 1, 1};
constexpr uint8_t STATIC_MASK_OCTETS[4]  = {255, 255, 255, 0};
constexpr uint8_t STATIC_DNS_OCTETS[4]   = {192, 168, 1, 1};

inline bool isDualMicPod() {
  uint8_t mac[6] = {0};
  esp_read_mac(mac, ESP_MAC_WIFI_STA);
  return memcmp(mac, POD2_BASE_MAC, 6) == 0;
}

inline IPAddress podStaticIp() {
  return isDualMicPod()
      ? IPAddress(STATIC_IP_POD2_OCTETS[0], STATIC_IP_POD2_OCTETS[1], STATIC_IP_POD2_OCTETS[2], STATIC_IP_POD2_OCTETS[3])
      : IPAddress(STATIC_IP_OCTETS[0], STATIC_IP_OCTETS[1], STATIC_IP_OCTETS[2], STATIC_IP_OCTETS[3]);
}

inline const char* podMdnsHostname() {
  return isDualMicPod() ? MDNS_HOSTNAME_POD2 : MDNS_HOSTNAME;
}

// OptiPlex Hub Endpoints
constexpr const char* OPTIPLEX_TRIGGER_URL   = "http://192.168.1.152:8766/api/clicker/trigger";
constexpr const char* OPTIPLEX_TELEMETRY_URL = "http://192.168.1.152:8766/api/clicker/telemetry";
constexpr uint32_t TELEMETRY_HEARTBEAT_MS    = 300000UL;  // 5 min awake heartbeat (no sleep reset)

// Seeed XIAO ESP32-C6 RF Antenna Switch (LOW/LOW = internal ceramic antenna active)
constexpr int PIN_RF_SW_PWR = 3;
constexpr int PIN_RF_SW_CFG = 14;

// Active-LOW Tactile Switch wired to LP-capable GPIO (0..7 wake ESP32-C6 from deep sleep!)
constexpr int PIN_BTN1 = 1;    // D1 (GPIO1) -> SW1 Single Button (1x Check / 2x Record / 3x Undo / Hold Voice)
constexpr int PIN_BTN2 = -1;   // Disabled in v3.0.x (leaves D2/GPIO2 free for INMP441 SCK)
constexpr int PIN_BATT_ADC = 0; // A0 (GPIO0) -> 2x 220kohm divider from B+ (auto-detected)
constexpr float BATT_ADC_CAL = 1.026f;  // Calibrated on 2x220kohm divider (4.099V raw -> 4.205V CV ceiling)
constexpr int PIN_LED  = 15;   // Built-in yellow user LED (active LOW; strapping pin -> init post-rescue)

// INMP441 I2S MEMS Microphone (v3.1+, 16 kHz / 16-bit mono, L/R strapped to GND)
constexpr int PIN_MIC_SCK = 2;    // D2 / GPIO2  -> SCK (BCLK)
constexpr int PIN_MIC_WS  = 21;   // D3 / GPIO21 -> WS  (LRCLK)
constexpr int PIN_MIC_SD  = 22;   // D4 / GPIO22 -> SD  (DOUT)
constexpr int PIN_MIC_PWR = 23;   // D5 / GPIO23 -> Optional switched VDD for MK1/MK2 (40mA drive; cuts 0.8mA/mic INMP441 standby to 0 uA in deep sleep)
constexpr uint32_t MIC_SAMPLE_RATE = 16000;
constexpr uint8_t  DEFAULT_MIC_GAIN = 8;   // 8x (+18 dB) w/ soft limiter

// Haptic Coin ERM Motor (v5.0+ backplate, D10/GPIO18 -> 330R -> 2N2222A -> 1034 ERM + SMA flyback)
constexpr int PIN_HAPTIC = 18;
constexpr uint16_t DEFAULT_HAPTIC_MS = 160;  // Base ERM pulse duration (>=150 ms 1034 spin-up floor; tunable 40..300 ms in NVS/UI)

// LP502030 250 mAh LiPo Estimate Model (calibrated for WIFI_PS_MIN_MODEM ~22 mA average draw)
constexpr float BATT_CAPACITY_MAH = 250.0f;
constexpr float BATT_ACTIVE_MA    = 22.0f;

// Gesture & Power Management Timings
constexpr uint32_t DEBOUNCE_MS          = 15;   // Crisp tactile debounce; zero minimum-hold rejection
constexpr uint32_t MULTI_TAP_WINDOW_MS  = 280;  // Max gap between rapid taps for 2x/3x detection
constexpr uint32_t LONG_PRESS_MS        = 300;
constexpr uint16_t DEFAULT_PTT_TAIL_MS  = 150;  // Post-release tail in Pure True PTT mode (ms)
constexpr uint8_t  DEFAULT_PTT_MAX_SEC  = 6;    // Hard safety cap if button jams in Pure True PTT
constexpr uint16_t DEFAULT_SLEEP_MIN    = 30;   // Default 30 min idle timeout before deep sleep
constexpr uint32_t WORKOUT_AWAKE_MS     = static_cast<uint32_t>(DEFAULT_SLEEP_MIN) * 60UL * 1000UL;
constexpr uint32_t ESPNOW_IDLE_SLEEP_MS = 5000UL;  // Pure ESP-NOW sleeps 5s after last press/stream
constexpr uint32_t WAKE_BOOT_COMP_MS    = 35UL;    // Deep-sleep wake boot compensation for hold/tap timing
constexpr uint32_t WIFI_CONNECT_TIMEOUT_MS = 8000;
constexpr uint32_t WIFI_RTC_FALLBACK_MS    = 4000UL;   // Let cached BSSID/channel finish before fresh static scan
constexpr uint32_t WIFI_DHCP_FALLBACK_MS   = 9000UL;   // 5s fresh static scan window before DHCP fallback
constexpr uint32_t WIFI_RETRY_INTERVAL_MS  = 6000UL;   // Fast reconnect retry interval when offline
constexpr uint32_t WIFI_OFFLINE_SLEEP_MS   = 45000UL;  // Battery offline sleep cutoff (survives slow cold wake)
constexpr uint32_t BOOT_TELEM_SETTLE_MS    = 250UL;    // Let ARP/LwIP settle after WL_CONNECTED before boot POST
constexpr uint32_t BOOT_TELEM_RETRY_MS     = 2000UL;
constexpr uint8_t  BOOT_TELEM_MAX_TRIES    = 3;

// Button layout modes
enum class ButtonLayoutMode : uint8_t {
  TWO_BUTTON = 0,  // SW1: single=check (0ms!), long=undo | SW2: 1x=voice, 2x=record, 3x=undo, long=record
  ONE_BUTTON = 1   // SW1 & SW2 identical: 1x=check, 2x=record, 3x=undo, long=voice
};

constexpr ButtonLayoutMode DEFAULT_LAYOUT_MODE = ButtonLayoutMode::ONE_BUTTON;
