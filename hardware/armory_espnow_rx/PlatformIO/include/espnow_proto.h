#pragma once
#include <Arduino.h>
#include <stddef.h>
#include <stdint.h>

// =============================================================================
// Shared ESP-NOW + Stateless IMA-ADPCM + USB Serial Binary Framing Protocol
// Identical copy lives in:
//   - hardware/armory_strap_button/PlatformIO/include/espnow_proto.h
//   - hardware/armory_espnow_rx/PlatformIO/include/espnow_proto.h
// =============================================================================

constexpr uint8_t  ESPNOW_CHANNEL         = 11;
constexpr uint8_t  ESPNOW_MAGIC           = 0xA9;
constexpr size_t   ESPNOW_ADPCM_MAX_BYTES = 236;   // 1 + 472 = 473 samples (~29.56 ms @ 16 kHz)
constexpr size_t   ESPNOW_AUDIO_SAMPLES   = 1 + (ESPNOW_ADPCM_MAX_BYTES * 2);
constexpr uint16_t ESPNOW_HOT_STREAM_ID   = 0xFFFE; // Reserved continuous Always-Hot Mic stream

enum EspNowPktType : uint8_t {
  PKT_BUTTON    = 0x01,
  PKT_AUDIO     = 0x02,
  PKT_AUDIO_END = 0x03,
  PKT_ACK       = 0x81,
};

enum EspNowActionCode : uint8_t {
  ACT_CHECK       = 1,
  ACT_RECORD      = 2,
  ACT_UNDO        = 3,
  ACT_VOICE_START = 4,
  ACT_BOOT        = 6,
  ACT_PING        = 7,
  ACT_HEARTBEAT   = 8,
  ACT_SLEEP       = 9,
};

enum EspNowModeCode : uint8_t {
  MODE_UNCHANGED  = 0,
  MODE_WIFI       = 1,
  MODE_ESPNOW_PTT = 2,
  MODE_ESPNOW_HOT = 3,
};

enum EspNowGestureCode : uint8_t {
  GEST_SINGLE      = 1,
  GEST_DOUBLE      = 2,
  GEST_TRIPLE      = 3,
  GEST_LONG        = 4,
  GEST_WAKE_SINGLE = 5,
  GEST_WAKE_DOUBLE = 6,
  GEST_WAKE_TRIPLE = 7,
  GEST_WAKE_LONG   = 8,
};

enum EspNowAckCmd : uint8_t {
  ACK_OK             = 0,
  ACK_STOP_AUDIO     = 1,
  ACK_ENTER_WIFI_OTA = 2,
  ACK_SLEEP_NOW      = 3,
  ACK_SET_MODE       = 4,
};

// Serial framing between ArmoryEspNowRx and OptiPlex Python bridge
constexpr uint8_t SER_SYNC0           = 0xAA;
constexpr uint8_t SER_SYNC1           = 0x55;
constexpr uint8_t SER_FRAME_BUTTON    = 0x01;
constexpr uint8_t SER_FRAME_AUDIO     = 0x02;
constexpr uint8_t SER_FRAME_AUDIO_END = 0x03;
constexpr uint8_t SER_FRAME_HELLO     = 0x10;
constexpr uint8_t SER_CMD_PING        = 0x20;
constexpr uint8_t SER_CMD_STOP_AUDIO  = 0x21;
constexpr uint8_t SER_CMD_QUEUE_OTA   = 0x22;
constexpr uint8_t SER_CMD_SET_MODE    = 0x23;
constexpr uint8_t SER_CMD_SLEEP_NOW   = 0x24;

struct __attribute__((packed)) EspNowButtonPkt {
  uint8_t  magic;
  uint8_t  type;
  uint16_t seq;
  uint8_t  action;
  uint8_t  gesture;
  uint8_t  flags;      // bit0 = cold_wake, bit1 = adc_valid, bit2 = mic_ready, bit3 = hot_mic_active
  uint8_t  mode_code;  // EspNowModeCode currently running on clicker
  uint16_t batt_mv;
  uint32_t awake_sec;
  uint16_t boot_count;
  uint16_t wake_ms;
  uint16_t stream_id;
};
static_assert(sizeof(EspNowButtonPkt) == 20, "EspNowButtonPkt size mismatch");

struct __attribute__((packed)) EspNowAudioPkt {
  uint8_t  magic;
  uint8_t  type;
  uint16_t stream_id;
  uint16_t chunk_seq;
  int16_t  pred;
  uint8_t  step_idx;
  uint8_t  n_bytes;
  uint16_t reserved;
  uint8_t  data[ESPNOW_ADPCM_MAX_BYTES];
};
static_assert(sizeof(EspNowAudioPkt) == 248, "EspNowAudioPkt must fit <= 250B ESP-NOW v1 MTU");

struct __attribute__((packed)) EspNowAudioEndPkt {
  uint8_t  magic;
  uint8_t  type;
  uint16_t stream_id;
  uint16_t total_chunks;
  uint16_t batt_mv;
  uint8_t  reason;     // 0=max_sec, 1=vad_stop_ack, 2=err
  uint8_t  reserved;
};
static_assert(sizeof(EspNowAudioEndPkt) == 10, "EspNowAudioEndPkt size mismatch");

struct __attribute__((packed)) EspNowAckPkt {
  uint8_t  magic;
  uint8_t  type;
  uint16_t ack_seq;
  uint8_t  cmd;
  uint16_t stream_id;
  uint8_t  arg;
};
static_assert(sizeof(EspNowAckPkt) == 8, "EspNowAckPkt size mismatch");

inline uint8_t espnowCrc8(const uint8_t* data, size_t len) {
  uint8_t crc = 0x00;
  for (size_t i = 0; i < len; ++i) {
    crc ^= data[i];
    for (int b = 0; b < 8; ++b) {
      crc = (crc & 0x80) ? static_cast<uint8_t>((crc << 1) ^ 0x07) : static_cast<uint8_t>(crc << 1);
    }
  }
  return crc;
}

struct ImaAdpcmState {
  int16_t pred = 0;
  int8_t  idx  = 0;
};

inline size_t imaAdpcmEncodeBlock(
    const int16_t* pcm,
    size_t nSamples,
    uint8_t* outBytes,
    int16_t& outPred,
    uint8_t& outIdx,
    ImaAdpcmState& st) {
  static constexpr int8_t kIndexTable[16] = {
      -1, -1, -1, -1, 2, 4, 6, 8,
      -1, -1, -1, -1, 2, 4, 6, 8,
  };
  static constexpr int16_t kStepTable[89] = {
      7,     8,     9,     10,    11,    12,    13,    14,    16,    17,
      19,    21,    23,    25,    28,    31,    34,    37,    41,    45,
      50,    55,    60,    66,    73,    80,    88,    97,    107,   118,
      130,   143,   157,   173,   190,   209,   230,   253,   279,   307,
      337,   371,   408,   449,   494,   544,   598,   658,   724,   796,
      876,   963,   1060,  1166,  1282,  1411,  1552,  1707,  1878,  2066,
      2272,  2499,  2749,  3024,  3327,  3660,  4026,  4428,  4871,  5358,
      5894,  6484,  7132,  7845,  8630,  9493,  10442, 11487, 12635, 13899,
      15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767,
  };

  if (nSamples == 0) {
    outPred = 0;
    outIdx = 0;
    return 0;
  }
  int32_t pred = pcm[0];
  int32_t idx = st.idx;
  if (idx < 0) idx = 0;
  if (idx > 88) idx = 88;
  outPred = static_cast<int16_t>(pred);
  outIdx = static_cast<uint8_t>(idx);

  size_t outPos = 0;
  uint8_t packed = 0;
  for (size_t i = 1; i < nSamples; ++i) {
    const int32_t step = kStepTable[idx];
    int32_t diff = static_cast<int32_t>(pcm[i]) - pred;
    uint8_t code = 0;
    if (diff < 0) {
      code = 8;
      diff = -diff;
    }
    int32_t vpdiff = step >> 3;
    if (diff >= step) {
      code |= 4;
      diff -= step;
      vpdiff += step;
    }
    if (diff >= (step >> 1)) {
      code |= 2;
      diff -= (step >> 1);
      vpdiff += (step >> 1);
    }
    if (diff >= (step >> 2)) {
      code |= 1;
      vpdiff += (step >> 2);
    }
    if (code & 8) {
      pred -= vpdiff;
    } else {
      pred += vpdiff;
    }
    if (pred > 32767) pred = 32767;
    else if (pred < -32768) pred = -32768;

    idx += kIndexTable[code];
    if (idx < 0) idx = 0;
    else if (idx > 88) idx = 88;

    const size_t k = i - 1;
    if ((k & 1U) == 0U) {
      packed = code & 0x0F;
    } else {
      outBytes[outPos++] = static_cast<uint8_t>(packed | ((code & 0x0F) << 4));
    }
  }
  if (((nSamples - 1) & 1U) != 0U) {
    outBytes[outPos++] = packed;
  }
  st.pred = static_cast<int16_t>(pred);
  st.idx = static_cast<int8_t>(idx);
  return outPos;
}
