#include <Arduino.h>
#include <WiFi.h>
#include <driver/usb_serial_jtag.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <stdio.h>
#include <string.h>

#include "espnow_proto.h"

constexpr int PIN_RF_SW_PWR = 3;
constexpr int PIN_RF_SW_CFG = 14;
constexpr int PIN_LED       = 15;  // Built-in yellow LED (active LOW)

struct RxQueueItem {
  uint8_t  mac[6];
  int8_t   rssi;
  uint16_t len;
  uint8_t  data[250];
};

constexpr size_t MAX_ESPNOW_PEERS = 4;

struct PeerEntry {
  bool     used         = false;
  uint8_t  mac[6]       = {0};
  uint32_t lastSeenMs   = 0;
  uint16_t lastStreamId = 0;
  uint16_t stopStreamId = 0;
};

static QueueHandle_t gRxQueue = nullptr;
static PeerEntry gPeers[MAX_ESPNOW_PEERS] = {};
static bool     gOtaQueued        = false;
static uint32_t gOtaArmedUntilMs  = 0;
static uint16_t gOtaLastSeq       = 0;
static bool     gSleepQueued      = false;
static uint32_t gSleepArmedUntilMs = 0;
static uint16_t gSleepLastSeq     = 0;
static uint8_t  gDesiredMode      = MODE_UNCHANGED;
static uint32_t gLastAsyncCtrlMs  = 0;
static uint32_t gRxCount          = 0;
static volatile uint32_t gRxDrops = 0;
static uint32_t gLedOffAtMs       = 0;
static bool     gStartupHelloSent = false;

static inline bool isBeforeDeadline(uint32_t nowMs, uint32_t deadlineMs) {
  return static_cast<int32_t>(nowMs - deadlineMs) < 0;
}

static inline bool hasReachedDeadline(uint32_t nowMs, uint32_t deadlineMs) {
  return static_cast<int32_t>(nowMs - deadlineMs) >= 0;
}

static inline uint32_t makeNonZeroDeadline(uint32_t nowMs, uint32_t deltaMs) {
  const uint32_t dl = nowMs + deltaMs;
  return (dl == 0UL) ? 1UL : dl;
}

static const char* modeCodeToStr(uint8_t code) {
  if (code == MODE_WIFI) return "wifi";
  if (code == MODE_ESPNOW_PTT) return "espnow_ptt";
  if (code == MODE_ESPNOW_HOT) return "espnow_hot";
  return "";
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

static void pulseLed(uint32_t ms = 35) {
  digitalWrite(PIN_LED, LOW);
  gLedOffAtMs = makeNonZeroDeadline(millis(), ms);
}

static void sendSerialFrame(uint8_t frameType, const uint8_t* payload, uint16_t len) {
  if (!usb_serial_jtag_is_connected()) {
    return;
  }
  uint8_t hdr[5] = {
      SER_SYNC0,
      SER_SYNC1,
      frameType,
      static_cast<uint8_t>(len & 0xFF),
      static_cast<uint8_t>((len >> 8) & 0xFF),
  };
  uint8_t crc = 0x00;
  // CRC8 covers [frameType, len_lo, len_hi] + payload
  crc = espnowCrc8(hdr + 2, 3);
  for (uint16_t i = 0; i < len; ++i) {
    crc ^= payload[i];
    for (int b = 0; b < 8; ++b) {
      crc = (crc & 0x80) ? static_cast<uint8_t>((crc << 1) ^ 0x07) : static_cast<uint8_t>(crc << 1);
    }
  }
  Serial.write(hdr, sizeof(hdr));
  if (len > 0 && payload != nullptr) {
    Serial.write(payload, len);
  }
  Serial.write(&crc, 1);
}

static void sendHelloFrame() {
  uint8_t mac[6] = {0};
  esp_wifi_get_mac(WIFI_IF_STA, mac);
  char macStr[20];
  snprintf(macStr, sizeof(macStr), "%02X:%02X:%02X:%02X:%02X:%02X",
           mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
  char buf[280];
  int n = snprintf(
      buf, sizeof(buf),
      "{\"device\":\"ArmoryEspNowRx\",\"rev\":\"v1.2.0\",\"mac\":\"%s\",\"ch\":%u,"
      "\"rx_count\":%lu,\"rx_drops\":%lu,\"ota_queued\":%s,\"sleep_queued\":%s,\"desired_mode\":\"%s\"}",
      macStr,
      static_cast<unsigned>(ESPNOW_CHANNEL),
      static_cast<unsigned long>(gRxCount),
      static_cast<unsigned long>(gRxDrops),
      gOtaQueued ? "true" : "false",
      gSleepQueued ? "true" : "false",
      modeCodeToStr(gDesiredMode));
  if (n > 0) {
    sendSerialFrame(SER_FRAME_HELLO, reinterpret_cast<const uint8_t*>(buf), static_cast<uint16_t>(n));
  }
}

static PeerEntry* findPeer(const uint8_t* mac) {
  if (!mac) return nullptr;
  for (size_t i = 0; i < MAX_ESPNOW_PEERS; ++i) {
    if (gPeers[i].used && memcmp(gPeers[i].mac, mac, 6) == 0) {
      return &gPeers[i];
    }
  }
  return nullptr;
}

static PeerEntry* mostRecentPeer(uint32_t nowMs) {
  PeerEntry* best = nullptr;
  uint32_t bestAge = UINT32_MAX;
  for (size_t i = 0; i < MAX_ESPNOW_PEERS; ++i) {
    if (!gPeers[i].used) continue;
    const uint32_t age = nowMs - gPeers[i].lastSeenMs;
    if (best == nullptr || age < bestAge) {
      best = &gPeers[i];
      bestAge = age;
    }
  }
  return best;
}

static PeerEntry* findPeerByStream(uint16_t sid, uint32_t nowMs) {
  PeerEntry* best = nullptr;
  uint32_t bestAge = UINT32_MAX;
  if (sid != 0) {
    for (size_t i = 0; i < MAX_ESPNOW_PEERS; ++i) {
      if (!gPeers[i].used || gPeers[i].lastStreamId != sid) continue;
      const uint32_t age = nowMs - gPeers[i].lastSeenMs;
      if (best == nullptr || age < bestAge) {
        best = &gPeers[i];
        bestAge = age;
      }
    }
  }
  return (best != nullptr) ? best : mostRecentPeer(nowMs);
}

static PeerEntry* ensurePeer(const uint8_t* mac, uint32_t nowMs = 0, uint16_t streamId = 0, bool updateStream = false) {
  if (!esp_now_is_peer_exist(mac)) {
    esp_now_peer_info_t peer = {};
    memcpy(peer.peer_addr, mac, 6);
    peer.channel = ESPNOW_CHANNEL;
    peer.ifidx = WIFI_IF_STA;
    peer.encrypt = false;
    esp_now_add_peer(&peer);
  }
  const uint32_t ts = (nowMs != 0) ? nowMs : millis();
  PeerEntry* slot = findPeer(mac);
  if (slot == nullptr) {
    size_t targetIdx = 0;
    bool foundEmpty = false;
    uint32_t oldestAge = 0;
    for (size_t i = 0; i < MAX_ESPNOW_PEERS; ++i) {
      if (!gPeers[i].used) {
        targetIdx = i;
        foundEmpty = true;
        break;
      }
      const uint32_t age = ts - gPeers[i].lastSeenMs;
      if (age >= oldestAge) {
        oldestAge = age;
        targetIdx = i;
      }
    }
    slot = &gPeers[targetIdx];
    *slot = PeerEntry{};
    slot->used = true;
    memcpy(slot->mac, mac, 6);
  }
  slot->lastSeenMs = ts;
  if (updateStream) {
    slot->lastStreamId = streamId;
  }
  return slot;
}

static void sendAckTo(const uint8_t* mac, uint16_t ackSeq, uint8_t cmd, uint16_t streamId = 0, uint8_t arg = 0) {
  ensurePeer(mac);
  EspNowAckPkt ack = {};
  ack.magic = ESPNOW_MAGIC;
  ack.type = PKT_ACK;
  ack.ack_seq = ackSeq;
  ack.cmd = cmd;
  ack.stream_id = streamId;
  ack.arg = arg;
  esp_now_send(mac, reinterpret_cast<const uint8_t*>(&ack), sizeof(ack));
}

static void onEspNowRecv(const esp_now_recv_info_t* info, const uint8_t* data, int len) {
  if (!info || !data || len < 2 || len > 250 || data[0] != ESPNOW_MAGIC || !gRxQueue) {
    return;
  }
  RxQueueItem item = {};
  memcpy(item.mac, info->src_addr, 6);
  item.rssi = (info->rx_ctrl != nullptr) ? static_cast<int8_t>(info->rx_ctrl->rssi) : static_cast<int8_t>(-60);
  item.len = static_cast<uint16_t>(len);
  memcpy(item.data, data, static_cast<size_t>(len));
  // onEspNowRecv runs in the Wi-Fi task context (non-ISR), so use xQueueSend.
  if (xQueueSend(gRxQueue, &item, 0) != pdTRUE) {
    gRxDrops = gRxDrops + 1;
  }
}

static void handleSerialCmd(uint8_t cmdType, const uint8_t* payload, uint16_t len) {
  const uint32_t nowMs = millis();
  if (cmdType == SER_CMD_PING) {
    sendHelloFrame();
  } else if (cmdType == SER_CMD_STOP_AUDIO && len >= 2) {
    uint16_t sid = static_cast<uint16_t>(payload[0]) | (static_cast<uint16_t>(payload[1]) << 8);
    if (len >= 8) {
      PeerEntry* p = ensurePeer(payload + 2, nowMs);
      if (p != nullptr) {
        p->stopStreamId = sid;
        sendAckTo(p->mac, 0, ACK_STOP_AUDIO, sid, 0);
      }
    } else {
      PeerEntry* p = findPeerByStream(sid, nowMs);
      if (p != nullptr) {
        p->stopStreamId = sid;
        sendAckTo(p->mac, 0, ACK_STOP_AUDIO, sid, 0);
      }
    }
  } else if (cmdType == SER_CMD_QUEUE_OTA && len >= 1) {
    gOtaQueued = (payload[0] != 0);
    if (!gOtaQueued) gOtaArmedUntilMs = 0;
    sendHelloFrame();
  } else if (cmdType == SER_CMD_SET_MODE && len >= 1) {
    uint8_t m = payload[0];
    if (m <= MODE_ESPNOW_HOT) {
      gDesiredMode = m;
      if (gDesiredMode != MODE_UNCHANGED) {
        if (len >= 7) {
          sendAckTo(payload + 1, 0, ACK_SET_MODE, 0, gDesiredMode);
        } else {
          for (size_t i = 0; i < MAX_ESPNOW_PEERS; ++i) {
            if (gPeers[i].used) {
              sendAckTo(gPeers[i].mac, 0, ACK_SET_MODE, 0, gDesiredMode);
            }
          }
        }
      }
      sendHelloFrame();
    }
  } else if (cmdType == SER_CMD_SLEEP_NOW && len >= 1) {
    gSleepQueued = (payload[0] != 0);
    if (!gSleepQueued) gSleepArmedUntilMs = 0;
    if (gSleepQueued) {
      if (len >= 7) {
        sendAckTo(payload + 1, 0, ACK_SLEEP_NOW, 0, 0);
      } else {
        for (size_t i = 0; i < MAX_ESPNOW_PEERS; ++i) {
          if (gPeers[i].used) {
            sendAckTo(gPeers[i].mac, 0, ACK_SLEEP_NOW, 0, 0);
          }
        }
      }
    }
    sendHelloFrame();
  }
}

static void pumpSerialRx() {
  enum ParseState { WAIT_S0, WAIT_S1, READ_TYPE, READ_LEN_LO, READ_LEN_HI, READ_PAYLOAD, READ_CRC };
  static ParseState st = WAIT_S0;
  static uint8_t fType = 0;
  static uint16_t fLen = 0;
  static uint16_t fPos = 0;
  static uint8_t fBuf[64];

  while (Serial.available() > 0) {
    uint8_t b = static_cast<uint8_t>(Serial.read());
    switch (st) {
      case WAIT_S0:
        if (b == SER_SYNC0) st = WAIT_S1;
        break;
      case WAIT_S1:
        st = (b == SER_SYNC1) ? READ_TYPE : (b == SER_SYNC0 ? WAIT_S1 : WAIT_S0);
        break;
      case READ_TYPE:
        fType = b;
        st = READ_LEN_LO;
        break;
      case READ_LEN_LO:
        fLen = b;
        st = READ_LEN_HI;
        break;
      case READ_LEN_HI:
        fLen |= static_cast<uint16_t>(b) << 8;
        if (fLen > sizeof(fBuf)) {
          st = WAIT_S0;
        } else {
          fPos = 0;
          st = (fLen == 0) ? READ_CRC : READ_PAYLOAD;
        }
        break;
      case READ_PAYLOAD:
        fBuf[fPos++] = b;
        if (fPos >= fLen) st = READ_CRC;
        break;
      case READ_CRC: {
        uint8_t hdr[3] = {fType, static_cast<uint8_t>(fLen & 0xFF), static_cast<uint8_t>((fLen >> 8) & 0xFF)};
        uint8_t crc = espnowCrc8(hdr, 3);
        for (uint16_t i = 0; i < fLen; ++i) {
          crc ^= fBuf[i];
          for (int k = 0; k < 8; ++k) {
            crc = (crc & 0x80) ? static_cast<uint8_t>((crc << 1) ^ 0x07) : static_cast<uint8_t>(crc << 1);
          }
        }
        if (crc == b) {
          handleSerialCmd(fType, fBuf, fLen);
        }
        st = WAIT_S0;
        break;
      }
    }
  }
}

void setup() {
  Serial.setTxBufferSize(4096);
  Serial.setTxTimeoutMs(5);
  Serial.begin(921600);
  selectCeramicAntenna(true);
  pinMode(PIN_LED, OUTPUT);
  digitalWrite(PIN_LED, HIGH);

  gRxQueue = xQueueCreate(48, sizeof(RxQueueItem));

  WiFi.mode(WIFI_STA);
  WiFi.disconnect();
  WiFi.setSleep(false);
  esp_wifi_set_promiscuous(true);
  esp_wifi_set_channel(ESPNOW_CHANNEL, WIFI_SECOND_CHAN_NONE);
  esp_wifi_set_promiscuous(false);

  if (esp_now_init() == ESP_OK) {
    esp_now_register_recv_cb(onEspNowRecv);
  }
}

void loop() {
  if (!gStartupHelloSent && millis() >= 500UL) {
    gStartupHelloSent = true;
    sendHelloFrame();
  }

  pumpSerialRx();

  const uint32_t nowMs = millis();
  RxQueueItem item = {};
  while (gRxQueue && xQueueReceive(gRxQueue, &item, 0) == pdTRUE) {
    gRxCount++;
    const uint8_t pktType = item.data[1];
    if (pktType == PKT_BUTTON && item.len == sizeof(EspNowButtonPkt)) {
      const auto* pkt = reinterpret_cast<const EspNowButtonPkt*>(item.data);
      PeerEntry* peer = ensurePeer(item.mac, nowMs, pkt->stream_id, pkt->action == ACT_VOICE_START);
      uint8_t ackCmd = ACK_OK;
      uint8_t ackArg = 0;
      bool sendHelloNow = false;

      if (gOtaQueued || (gOtaArmedUntilMs != 0 && isBeforeDeadline(nowMs, gOtaArmedUntilMs) && gOtaLastSeq == pkt->seq)) {
        ackCmd = ACK_ENTER_WIFI_OTA;
        if (gOtaQueued) {
          gOtaQueued = false;
          gOtaArmedUntilMs = makeNonZeroDeadline(nowMs, 2000UL);
          gOtaLastSeq = pkt->seq;
          sendHelloNow = true;
        }
      } else if (gSleepQueued || (gSleepArmedUntilMs != 0 && isBeforeDeadline(nowMs, gSleepArmedUntilMs) && gSleepLastSeq == pkt->seq)) {
        ackCmd = ACK_SLEEP_NOW;
        if (gSleepQueued) {
          gSleepQueued = false;
          gSleepArmedUntilMs = makeNonZeroDeadline(nowMs, 2000UL);
          gSleepLastSeq = pkt->seq;
          sendHelloNow = true;
        }
      } else if (gDesiredMode != MODE_UNCHANGED && pkt->mode_code != gDesiredMode) {
        ackCmd = ACK_SET_MODE;
        ackArg = gDesiredMode;
      }

      sendAckTo(item.mac, pkt->seq, ackCmd, pkt->stream_id, ackArg);
      if (sendHelloNow) {
        sendHelloFrame();
      }
      if (pkt->action == ACT_VOICE_START && peer != nullptr) {
        peer->stopStreamId = 0;
      }
      uint8_t out[6 + 1 + sizeof(EspNowButtonPkt)];
      memcpy(out, item.mac, 6);
      out[6] = static_cast<uint8_t>(item.rssi);
      memcpy(out + 7, item.data, sizeof(EspNowButtonPkt));
      sendSerialFrame(SER_FRAME_BUTTON, out, sizeof(out));
      pulseLed(45);
    } else if (pktType == PKT_AUDIO && item.len >= 12) {
      const auto* pkt = reinterpret_cast<const EspNowAudioPkt*>(item.data);
      if (pkt->n_bytes <= ESPNOW_ADPCM_MAX_BYTES && item.len >= (12U + pkt->n_bytes)) {
        PeerEntry* peer = ensurePeer(item.mac, nowMs, pkt->stream_id, pkt->stream_id != ESPNOW_HOT_STREAM_ID);
        if (peer != nullptr && peer->stopStreamId != 0 && pkt->stream_id == peer->stopStreamId) {
          sendAckTo(item.mac, 0, ACK_STOP_AUDIO, peer->stopStreamId, 0);
        } else if (pkt->stream_id == ESPNOW_HOT_STREAM_ID && (nowMs - gLastAsyncCtrlMs) >= 250UL) {
          if (gOtaQueued) {
            gLastAsyncCtrlMs = nowMs;
            gOtaQueued = false;
            gOtaArmedUntilMs = makeNonZeroDeadline(nowMs, 2000UL);
            sendAckTo(item.mac, 0, ACK_ENTER_WIFI_OTA, 0, 0);
            sendHelloFrame();
          } else if (gSleepQueued) {
            gLastAsyncCtrlMs = nowMs;
            gSleepQueued = false;
            gSleepArmedUntilMs = makeNonZeroDeadline(nowMs, 2000UL);
            sendAckTo(item.mac, 0, ACK_SLEEP_NOW, 0, 0);
            sendHelloFrame();
          } else if (gDesiredMode != MODE_UNCHANGED && gDesiredMode != MODE_ESPNOW_HOT) {
            gLastAsyncCtrlMs = nowMs;
            sendAckTo(item.mac, 0, ACK_SET_MODE, 0, gDesiredMode);
          }
        }
        uint8_t out[8 + ESPNOW_ADPCM_MAX_BYTES + 6];
        memcpy(out + 0, &pkt->stream_id, 2);
        memcpy(out + 2, &pkt->chunk_seq, 2);
        memcpy(out + 4, &pkt->pred, 2);
        out[6] = pkt->step_idx;
        out[7] = pkt->n_bytes;
        memcpy(out + 8, pkt->data, pkt->n_bytes);
        memcpy(out + 8 + pkt->n_bytes, item.mac, 6);
        sendSerialFrame(SER_FRAME_AUDIO, out, static_cast<uint16_t>(8 + pkt->n_bytes + 6));
      }
    } else if (pktType == PKT_AUDIO_END && item.len == sizeof(EspNowAudioEndPkt)) {
      const auto* pkt = reinterpret_cast<const EspNowAudioEndPkt*>(item.data);
      PeerEntry* peer = findPeer(item.mac);
      if (peer != nullptr && peer->stopStreamId == pkt->stream_id) {
        peer->stopStreamId = 0;
      }
      uint8_t out[7 + 6];
      memcpy(out + 0, &pkt->stream_id, 2);
      memcpy(out + 2, &pkt->total_chunks, 2);
      memcpy(out + 4, &pkt->batt_mv, 2);
      out[6] = pkt->reason;
      memcpy(out + 7, item.mac, 6);
      sendSerialFrame(SER_FRAME_AUDIO_END, out, sizeof(out));
      pulseLed(25);
    }
  }

  const uint32_t ledNowMs = millis();
  if (gLedOffAtMs != 0 && hasReachedDeadline(ledNowMs, gLedOffAtMs)) {
    gLedOffAtMs = 0;
    digitalWrite(PIN_LED, HIGH);
  }
  delay(1);
}
