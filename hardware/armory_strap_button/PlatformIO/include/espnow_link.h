#pragma once
#include <Arduino.h>
#include <Preferences.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <string.h>

#include "espnow_proto.h"

class EspNowLink {
 public:
  void loadSavedRxMac(Preferences& prefs) {
    uint8_t savedMac[6] = {0};
    hasRxMac_ = false;
    if (prefs.getBytes("rx_mac", savedMac, 6) == 6 && !isZeroOrBroadcast(savedMac)) {
      memcpy(rxMac_, savedMac, 6);
      hasRxMac_ = true;
    } else {
      memset(rxMac_, 0, 6);
    }
  }

  bool begin(Preferences& prefs) {
    if (ready_) return true;
    prefs_ = &prefs;
    loadSavedRxMac(prefs);

    WiFi.persistent(false);
    WiFi.mode(WIFI_STA);
    WiFi.disconnect();
    WiFi.setSleep(false);
    esp_wifi_set_promiscuous(true);
    esp_wifi_set_channel(ESPNOW_CHANNEL, WIFI_SECOND_CHAN_NONE);
    esp_wifi_set_promiscuous(false);

    if (esp_now_init() != ESP_OK) {
      return false;
    }
    sInstance_ = this;
    esp_now_register_recv_cb(onRecvStatic);
    esp_now_register_send_cb(onSendStatic);

    addPeerIfMissing(kBroadcastMac_);
    if (hasRxMac_) {
      addPeerIfMissing(rxMac_);
    }
    ready_ = true;
    return true;
  }

  void end() {
    if (!ready_) return;
    esp_now_deinit();
    ready_ = false;
    sInstance_ = nullptr;
  }

  bool isReady() const { return ready_; }
  bool hasRxMac() const { return hasRxMac_; }

  void getRxMacString(char* out, size_t len) const {
    if (!hasRxMac_) {
      snprintf(out, len, "unpaired");
      return;
    }
    snprintf(out, len, "%02X:%02X:%02X:%02X:%02X:%02X",
             rxMac_[0], rxMac_[1], rxMac_[2], rxMac_[3], rxMac_[4], rxMac_[5]);
  }

  bool setRxMacString(Preferences& prefs, const char* macStr) {
    if (!macStr || macStr[0] == '\0') return false;
    unsigned int b[6] = {0};
    if (sscanf(macStr, "%2x:%2x:%2x:%2x:%2x:%2x", &b[0], &b[1], &b[2], &b[3], &b[4], &b[5]) != 6) {
      return false;
    }
    uint8_t cand[6] = {
        static_cast<uint8_t>(b[0]), static_cast<uint8_t>(b[1]), static_cast<uint8_t>(b[2]),
        static_cast<uint8_t>(b[3]), static_cast<uint8_t>(b[4]), static_cast<uint8_t>(b[5]),
    };
    if (isZeroOrBroadcast(cand)) return false;
    memcpy(rxMac_, cand, 6);
    hasRxMac_ = true;
    prefs.putBytes("rx_mac", rxMac_, 6);
    if (ready_) {
      addPeerIfMissing(rxMac_);
    }
    return true;
  }

  void clearRxMac(Preferences& prefs) {
    prefs.remove("rx_mac");
    hasRxMac_ = false;
    memset(rxMac_, 0, 6);
  }

  bool sendButtonAndWaitAck(const EspNowButtonPkt& pkt, uint8_t& outAckCmd, uint8_t& outAckArg, uint32_t timeoutMs = 150) {
    outAckCmd = ACK_OK;
    outAckArg = 0;
    if (!ready_) return false;

    const bool hadCached = hasRxMac_;
    if (hadCached && trySendButton(rxMac_, pkt, timeoutMs)) {
      outAckCmd = lastAckCmd_;
      outAckArg = lastAckArg_;
      persistLearnedMacIfNeeded();
      return true;
    }
    // Fallback to broadcast if no cached RX MAC or unicast didn't ACK (e.g. swapped dongle)
    if (trySendButton(kBroadcastMac_, pkt, timeoutMs)) {
      outAckCmd = lastAckCmd_;
      outAckArg = lastAckArg_;
      persistLearnedMacIfNeeded();
      return true;
    }
    return false;
  }

  bool sendAudioChunk(const EspNowAudioPkt& pkt, bool requirePaired = false) {
    if (!ready_) return false;
    if (requirePaired && !hasRxMac_) return false;
    const uint8_t* dst = hasRxMac_ ? rxMac_ : kBroadcastMac_;
    sendDone_ = false;
    const size_t pktLen = 12U + static_cast<size_t>(pkt.n_bytes);
    if (esp_now_send(dst, reinterpret_cast<const uint8_t*>(&pkt), pktLen) != ESP_OK) {
      return false;
    }
    const uint32_t t0 = millis();
    while (!sendDone_ && (millis() - t0) < 15UL) {
      delayMicroseconds(250);
    }
    return sendOk_;
  }

  void sendAudioEnd(const EspNowAudioEndPkt& pkt) {
    if (!ready_) return;
    const uint8_t* dst = hasRxMac_ ? rxMac_ : kBroadcastMac_;
    for (int i = 0; i < 2; ++i) {
      sendDone_ = false;
      esp_now_send(dst, reinterpret_cast<const uint8_t*>(&pkt), sizeof(pkt));
      const uint32_t t0 = millis();
      while (!sendDone_ && (millis() - t0) < 12UL) {
        delayMicroseconds(250);
      }
      if (i == 0) delay(4);
    }
  }

  void clearStopFlag(uint16_t streamId) {
    if (stopStreamId_ == streamId) {
      stopStreamId_ = 0;
    }
  }

  bool stopRequestedFor(uint16_t streamId) const {
    return (streamId != 0) && (stopStreamId_ == streamId);
  }

  bool consumePendingOta() {
    if (!pendingOta_) return false;
    pendingOta_ = false;
    return true;
  }

  bool consumePendingSleep() {
    if (!pendingSleep_) return false;
    pendingSleep_ = false;
    return true;
  }

  bool consumePendingMode(uint8_t& outMode) {
    const uint8_t m = pendingModeArg_;
    if (m == MODE_UNCHANGED) return false;
    pendingModeArg_ = MODE_UNCHANGED;
    outMode = m;
    return true;
  }

  void syncLearnedMac() {
    persistLearnedMacIfNeeded();
  }

 private:
  static constexpr uint8_t kBroadcastMac_[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

  static bool isZeroOrBroadcast(const uint8_t* m) {
    bool all0 = true, allF = true;
    for (int i = 0; i < 6; ++i) {
      if (m[i] != 0x00) all0 = false;
      if (m[i] != 0xFF) allF = false;
    }
    return all0 || allF;
  }

  void addPeerIfMissing(const uint8_t* mac) {
    if (esp_now_is_peer_exist(mac)) return;
    esp_now_peer_info_t peer = {};
    memcpy(peer.peer_addr, mac, 6);
    peer.channel = ESPNOW_CHANNEL;
    peer.ifidx = WIFI_IF_STA;
    peer.encrypt = false;
    esp_now_add_peer(&peer);
  }

  bool trySendButton(const uint8_t* dst, const EspNowButtonPkt& pkt, uint32_t timeoutMs) {
    const uint32_t perTryMs = max<uint32_t>(35UL, timeoutMs / 3UL);
    for (int attempt = 0; attempt < 3; ++attempt) {
      ackReceived_ = false;
      sendDone_ = false;
      if (esp_now_send(dst, reinterpret_cast<const uint8_t*>(&pkt), sizeof(pkt)) != ESP_OK) {
        delay(5);
        continue;
      }
      const uint32_t t0 = millis();
      while ((millis() - t0) < perTryMs) {
        if (ackReceived_ && lastAckSeq_ == pkt.seq) {
          return true;
        }
        delay(1);
      }
    }
    return false;
  }

  void persistLearnedMacIfNeeded() {
    if (!hasLearnedMac_ || !prefs_) return;
    uint8_t cand[6];
    memcpy(cand, const_cast<const uint8_t*>(learnedMac_), 6);
    if (isZeroOrBroadcast(cand)) return;
    if (!hasRxMac_ || memcmp(rxMac_, cand, 6) != 0) {
      memcpy(rxMac_, cand, 6);
      hasRxMac_ = true;
      addPeerIfMissing(rxMac_);
      prefs_->putBytes("rx_mac", rxMac_, 6);
    }
    hasLearnedMac_ = false;
  }

  static void onSendStatic(const uint8_t* /*mac*/, esp_now_send_status_t status) {
    if (!sInstance_) return;
    sInstance_->sendOk_ = (status == ESP_NOW_SEND_SUCCESS);
    sInstance_->sendDone_ = true;
  }

  static void onRecvStatic(const esp_now_recv_info_t* info, const uint8_t* data, int len) {
    if (!sInstance_ || !info || !data || len != sizeof(EspNowAckPkt)) return;
    if (data[0] != ESPNOW_MAGIC || data[1] != PKT_ACK) return;
    EspNowAckPkt ack = {};
    memcpy(&ack, data, sizeof(ack));
    for (int i = 0; i < 6; ++i) {
      sInstance_->learnedMac_[i] = info->src_addr[i];
    }
    sInstance_->hasLearnedMac_ = true;

    if (ack.ack_seq == 0) {
      // Async push command from dongle (never stomp synchronous button ACK state!)
      if (ack.cmd == ACK_STOP_AUDIO && ack.stream_id != 0) {
        sInstance_->stopStreamId_ = ack.stream_id;
      } else if (ack.cmd == ACK_ENTER_WIFI_OTA) {
        sInstance_->pendingOta_ = true;
      } else if (ack.cmd == ACK_SLEEP_NOW) {
        sInstance_->pendingSleep_ = true;
      } else if (ack.cmd == ACK_SET_MODE && ack.arg != MODE_UNCHANGED) {
        sInstance_->pendingModeArg_ = ack.arg;
      }
      return;
    }

    sInstance_->lastAckSeq_ = ack.ack_seq;
    sInstance_->lastAckCmd_ = ack.cmd;
    sInstance_->lastAckArg_ = ack.arg;
    sInstance_->lastAckStreamId_ = ack.stream_id;
    sInstance_->ackReceived_ = true;
  }

  static inline EspNowLink* sInstance_ = nullptr;
  Preferences* prefs_ = nullptr;
  bool ready_ = false;
  bool hasRxMac_ = false;
  uint8_t rxMac_[6] = {0};

  volatile bool sendDone_ = false;
  volatile bool sendOk_ = false;
  volatile bool ackReceived_ = false;
  volatile uint16_t lastAckSeq_ = 0;
  volatile uint8_t lastAckCmd_ = ACK_OK;
  volatile uint8_t lastAckArg_ = 0;
  volatile uint16_t lastAckStreamId_ = 0;
  volatile uint16_t stopStreamId_ = 0;
  volatile bool pendingOta_ = false;
  volatile bool pendingSleep_ = false;
  volatile uint8_t pendingModeArg_ = MODE_UNCHANGED;
  volatile bool hasLearnedMac_ = false;
  volatile uint8_t learnedMac_[6] = {0};
};
