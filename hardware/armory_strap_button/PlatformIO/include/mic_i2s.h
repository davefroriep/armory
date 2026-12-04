#pragma once
#include <Arduino.h>
#include <WiFiClient.h>
#include <driver/i2s_std.h>
#include <math.h>

#include "pins_config.h"

struct MicLevelReport {
  bool ok = false;
  float rmsDbfs = -90.0f;
  float peakDbfs = -90.0f;
  int peakPct = 0;
  int nonzeroPct = 0;
  int32_t rawSample = 0;
  const char* status = "not_ready";
};

struct StereoMicLevelReport {
  bool ok = false;
  bool leftOk = false;
  bool rightOk = false;
  float leftRmsDbfs = -90.0f;
  float rightRmsDbfs = -90.0f;
  float leftPeakDbfs = -90.0f;
  float rightPeakDbfs = -90.0f;
  float deltaDb = 0.0f;
  int leftNonzeroPct = 0;
  int rightNonzeroPct = 0;
  const char* status = "not_ready";
};

class MicI2S {
 public:
  bool begin(bool stereo = false) {
    if (rxChan_ && stereoMode_ == stereo) return true;
    if (rxChan_) end();

    i2s_chan_config_t chanCfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    chanCfg.dma_desc_num = 6;
    chanCfg.dma_frame_num = 256;
    if (i2s_new_channel(&chanCfg, nullptr, &rxChan_) != ESP_OK) {
      rxChan_ = nullptr;
      return false;
    }

    i2s_std_config_t stdCfg = {};
    stdCfg.clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(MIC_SAMPLE_RATE);
    if (stereo) {
      stdCfg.slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO);
      stdCfg.slot_cfg.slot_mask = I2S_STD_SLOT_BOTH;
    } else {
      stdCfg.slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_MONO);
      stdCfg.slot_cfg.slot_mask = I2S_STD_SLOT_LEFT;  // ESP32-C6 macro defaults to BOTH; force LEFT (L/R -> GND)
    }
    stdCfg.gpio_cfg.mclk = I2S_GPIO_UNUSED;
    stdCfg.gpio_cfg.bclk = static_cast<gpio_num_t>(PIN_MIC_SCK);
    stdCfg.gpio_cfg.ws = static_cast<gpio_num_t>(PIN_MIC_WS);
    stdCfg.gpio_cfg.dout = I2S_GPIO_UNUSED;
    stdCfg.gpio_cfg.din = static_cast<gpio_num_t>(PIN_MIC_SD);
    stdCfg.gpio_cfg.invert_flags.mclk_inv = false;
    stdCfg.gpio_cfg.invert_flags.bclk_inv = false;
    stdCfg.gpio_cfg.invert_flags.ws_inv = false;

    if (i2s_channel_init_std_mode(rxChan_, &stdCfg) != ESP_OK) {
      i2s_del_channel(rxChan_);
      rxChan_ = nullptr;
      return false;
    }
    stereoMode_ = stereo;
    enabled_ = false;
    settled_ = false;
    hpXL_ = hpYL_ = hpXR_ = hpYR_ = 0.0f;
    return true;
  }

  bool reinitSlotMode(bool stereo) {
    if (rxChan_ && stereoMode_ == stereo) return true;
    end();
    return begin(stereo);
  }

  void end() {
    if (!rxChan_) return;
    disableNow();
    i2s_del_channel(rxChan_);
    rxChan_ = nullptr;
  }

  bool isReady() const { return rxChan_ != nullptr; }

  // Non-blocking I2S pre-warm during button hold so INMP441 & DC blocker settle before trigger fires.
  bool prewarm() {
    if (!rxChan_) return false;
    if (!enabled_) {
      if (i2s_channel_enable(rxChan_) != ESP_OK) return false;
      enabled_ = true;
      settled_ = false;
      hpXL_ = hpYL_ = hpXR_ = hpYR_ = 0.0f;
      enabledAtMs_ = millis();
    }
    lastUseMs_ = millis();
    return true;
  }

  void pumpWarmup() {
    if (!rxChan_ || !enabled_ || settled_) return;
    int32_t settleBuf[256];
    for (int iter = 0; iter < 4; ++iter) {
      size_t bytesRead = 0;
      if (i2s_channel_read(rxChan_, settleBuf, sizeof(settleBuf), &bytesRead, 0) != ESP_OK || bytesRead == 0) {
        break;
      }
      const size_t n = bytesRead / sizeof(int32_t);
      for (size_t i = 0; i < n; ++i) {
        (void)convertSample(settleBuf[i], 1.0f);
      }
    }
    if ((millis() - enabledAtMs_) >= 100UL) {
      settled_ = true;
    }
  }

  bool ensureEnabled() {
    if (!rxChan_) return false;
    int32_t settleBuf[256];
    if (enabled_ && (settled_ || (millis() - enabledAtMs_) >= 100UL)) {
      settled_ = true;
      // Already warmed during button hold: flush stale pre-trigger DMA frames with 0 ms blocking wait.
      for (int iter = 0; iter < 6; ++iter) {
        size_t bytesRead = 0;
        if (i2s_channel_read(rxChan_, settleBuf, sizeof(settleBuf), &bytesRead, 0) != ESP_OK || bytesRead == 0) {
          break;
        }
        const size_t n = bytesRead / sizeof(int32_t);
        for (size_t i = 0; i < n; ++i) {
          (void)convertSample(settleBuf[i], 1.0f);
        }
      }
      lastUseMs_ = millis();
      return true;
    }

    if (!enabled_) {
      if (i2s_channel_enable(rxChan_) != ESP_OK) return false;
      enabled_ = true;
      settled_ = false;
      hpXL_ = hpYL_ = hpXR_ = hpYR_ = 0.0f;
      enabledAtMs_ = millis();
    }

    // Finish remaining ~100 ms (1600 samples) while INMP441 wakes & DC blocker settles
    const uint32_t elapsedMs = millis() - enabledAtMs_;
    const uint32_t needSamples = (elapsedMs >= 100UL) ? 0UL : ((100UL - elapsedMs) * MIC_SAMPLE_RATE) / 1000UL;
    uint32_t discarded = 0;
    while (discarded < needSamples) {
      size_t bytesRead = 0;
      esp_err_t err = i2s_channel_read(rxChan_, settleBuf, sizeof(settleBuf), &bytesRead, 200);
      if (err != ESP_OK || bytesRead == 0) break;
      const size_t n = bytesRead / sizeof(int32_t);
      for (size_t i = 0; i < n; ++i) {
        (void)convertSample(settleBuf[i], 1.0f);
      }
      discarded += n;
    }
    settled_ = true;
    lastUseMs_ = millis();
    return true;
  }

  void disableNow() {
    if (rxChan_ && enabled_) {
      i2s_channel_disable(rxChan_);
      enabled_ = false;
      settled_ = false;
    }
  }

  void tickIdle(uint32_t now) {
    if (enabled_ && now >= lastUseMs_ && (now - lastUseMs_) >= 3000UL) {
      disableNow();
    }
  }

  bool sampleLevel(MicLevelReport& out, float gain = static_cast<float>(DEFAULT_MIC_GAIN), uint32_t windowMs = 40) {
    out = MicLevelReport{};
    if (!ensureEnabled()) {
      out.status = "not_ready";
      return false;
    }
    gain = constrain(gain, 1.0f, 16.0f);

    const uint32_t targetSamples = max(256UL, (windowMs * MIC_SAMPLE_RATE) / 1000UL);
    int32_t rawBuf[256];
    uint32_t total = 0;
    uint32_t nonzeroCount = 0;
    uint32_t railCount = 0;
    double sumSq = 0.0;
    int32_t peakAbs = 0;
    int32_t lastRaw = 0;

    while (total < targetSamples) {
      const size_t wantSamples = min<size_t>(256, targetSamples - total);
      size_t bytesRead = 0;
      if (i2s_channel_read(rxChan_, rawBuf, wantSamples * sizeof(int32_t), &bytesRead, 200) != ESP_OK || bytesRead == 0) {
        break;
      }
      const size_t n = bytesRead / sizeof(int32_t);
      for (size_t i = 0; i < n; ++i) {
        const int32_t r = rawBuf[i];
        lastRaw = r;
        if (r != 0) ++nonzeroCount;
        if (r == -1 || r == INT32_MAX || r == INT32_MIN) ++railCount;
        const int16_t s = convertSample(r, gain);
        const int32_t a = s < 0 ? -static_cast<int32_t>(s) : static_cast<int32_t>(s);
        if (a > peakAbs) peakAbs = a;
        sumSq += static_cast<double>(s) * static_cast<double>(s);
      }
      total += n;
    }

    lastUseMs_ = millis();
    if (total == 0) {
      out.status = "read_timeout";
      return false;
    }

    const float rms = static_cast<float>(sqrt(sumSq / static_cast<double>(total)));
    out.ok = true;
    out.rmsDbfs = 20.0f * log10f(max(rms, 0.5f) / 32768.0f);
    out.peakDbfs = 20.0f * log10f(max(static_cast<float>(peakAbs), 0.5f) / 32768.0f);
    out.peakPct = constrain(static_cast<int>(roundf((out.rmsDbfs + 70.0f) * 100.0f / 65.0f)), 0, 100);
    out.nonzeroPct = static_cast<int>((nonzeroCount * 100UL) / total);
    out.rawSample = lastRaw;
    if (nonzeroCount == 0) {
      out.status = "all_zeros";
    } else if (railCount > (total * 9UL) / 10UL) {
      out.status = "railing";
    } else {
      out.status = "ok";
    }
    return true;
  }

  bool streamWav(WiFiClient& client, uint8_t seconds, float gain, uint32_t* outSamplesSent = nullptr) {
    if (outSamplesSent) *outSamplesSent = 0;
    if (!ensureEnabled()) return false;
    seconds = constrain(seconds, static_cast<uint8_t>(1), static_cast<uint8_t>(6));
    gain = constrain(gain, 1.0f, 16.0f);

    const uint32_t totalSamples = static_cast<uint32_t>(seconds) * MIC_SAMPLE_RATE;
    const uint32_t dataBytes = totalSamples * sizeof(int16_t);
    const uint32_t totalBytes = 44UL + dataBytes;

    client.setNoDelay(true);

    char hdrHttp[240];
    snprintf(
        hdrHttp, sizeof(hdrHttp),
        "HTTP/1.1 200 OK\r\n"
        "Content-Type: audio/wav\r\n"
        "Content-Length: %lu\r\n"
        "Content-Disposition: inline; filename=\"armory_mic.wav\"\r\n"
        "Cache-Control: no-store\r\n"
        "Connection: close\r\n\r\n",
        static_cast<unsigned long>(totalBytes));
    client.print(hdrHttp);

    uint8_t wav[44] = {
        'R', 'I', 'F', 'F', 0, 0, 0, 0,
        'W', 'A', 'V', 'E', 'f', 'm', 't', ' ',
        16,  0,   0,   0,   1, 0, 1, 0,
        0,   0,   0,   0,   0, 0, 0, 0,
        2,   0,   16,  0,   'd', 'a', 't', 'a',
        0,   0,   0,   0
    };
    const uint32_t riffSize = 36UL + dataBytes;
    const uint32_t byteRate = MIC_SAMPLE_RATE * 2UL;
    memcpy(wav + 4, &riffSize, 4);
    memcpy(wav + 24, &MIC_SAMPLE_RATE, 4);
    memcpy(wav + 28, &byteRate, 4);
    memcpy(wav + 40, &dataBytes, 4);
    if (client.write(wav, sizeof(wav)) != sizeof(wav)) {
      lastUseMs_ = millis();
      return false;
    }

    int32_t rawBuf[256];
    int16_t pcmBuf[256];
    uint32_t sent = 0;
    while (sent < totalSamples && client.connected()) {
      const size_t wantSamples = min<size_t>(256, totalSamples - sent);
      size_t bytesRead = 0;
      esp_err_t err = i2s_channel_read(rxChan_, rawBuf, wantSamples * sizeof(int32_t), &bytesRead, 250);
      if (err != ESP_OK || bytesRead == 0) {
        yield();
        continue;
      }
      const size_t n = bytesRead / sizeof(int32_t);
      for (size_t i = 0; i < n; ++i) {
        pcmBuf[i] = convertSample(rawBuf[i], gain);
      }
      const size_t outBytes = n * sizeof(int16_t);
      const size_t written = client.write(reinterpret_cast<const uint8_t*>(pcmBuf), outBytes);
      if (written == 0) break;
      sent += static_cast<uint32_t>(n);
      yield();
    }

    client.flush();
    lastUseMs_ = millis();
    if (outSamplesSent) *outSamplesSent = sent;
    return sent >= totalSamples;
  }

  bool sampleStereoLevel(
      StereoMicLevelReport& out,
      float gain = static_cast<float>(DEFAULT_MIC_GAIN),
      uint32_t windowMs = 60) {
    out = StereoMicLevelReport{};
    if (!reinitSlotMode(true)) {
      out.status = "not_ready";
      (void)reinitSlotMode(false);
      return false;
    }
    if (!ensureEnabled()) {
      out.status = "not_ready";
      (void)reinitSlotMode(false);
      return false;
    }
    gain = constrain(gain, 1.0f, 16.0f);

    const uint32_t targetFrames = max(256UL, (windowMs * MIC_SAMPLE_RATE) / 1000UL);
    int32_t rawBuf[256];  // 128 stereo L/R pairs
    uint32_t frames = 0;
    uint32_t lNonzero = 0, rNonzero = 0;
    double lSumSq = 0.0, rSumSq = 0.0;
    int32_t lPeakAbs = 0, rPeakAbs = 0;

    while (frames < targetFrames) {
      const size_t wantFrames = min<size_t>(128, targetFrames - frames);
      size_t bytesRead = 0;
      if (i2s_channel_read(rxChan_, rawBuf, wantFrames * 2U * sizeof(int32_t), &bytesRead, 200) != ESP_OK || bytesRead == 0) {
        break;
      }
      const size_t nFrames = (bytesRead / sizeof(int32_t)) / 2U;
      for (size_t i = 0; i < nFrames; ++i) {
        const int32_t rl = rawBuf[2U * i];
        const int32_t rr = rawBuf[2U * i + 1U];
        if (rl != 0) ++lNonzero;
        if (rr != 0) ++rNonzero;
        const int16_t sl = convertSampleCh(rl, gain, hpXL_, hpYL_);
        const int16_t sr = convertSampleCh(rr, gain, hpXR_, hpYR_);
        const int32_t al = sl < 0 ? -static_cast<int32_t>(sl) : static_cast<int32_t>(sl);
        const int32_t ar = sr < 0 ? -static_cast<int32_t>(sr) : static_cast<int32_t>(sr);
        if (al > lPeakAbs) lPeakAbs = al;
        if (ar > rPeakAbs) rPeakAbs = ar;
        lSumSq += static_cast<double>(sl) * static_cast<double>(sl);
        rSumSq += static_cast<double>(sr) * static_cast<double>(sr);
      }
      frames += nFrames;
    }

    (void)reinitSlotMode(false);
    lastUseMs_ = millis();
    if (frames == 0) {
      out.status = "read_timeout";
      return false;
    }

    const float lRms = static_cast<float>(sqrt(lSumSq / static_cast<double>(frames)));
    const float rRms = static_cast<float>(sqrt(rSumSq / static_cast<double>(frames)));
    out.ok = true;
    out.leftRmsDbfs = 20.0f * log10f(max(lRms, 0.5f) / 32768.0f);
    out.rightRmsDbfs = 20.0f * log10f(max(rRms, 0.5f) / 32768.0f);
    out.leftPeakDbfs = 20.0f * log10f(max(static_cast<float>(lPeakAbs), 0.5f) / 32768.0f);
    out.rightPeakDbfs = 20.0f * log10f(max(static_cast<float>(rPeakAbs), 0.5f) / 32768.0f);
    out.deltaDb = out.leftRmsDbfs - out.rightRmsDbfs;
    out.leftNonzeroPct = static_cast<int>((lNonzero * 100UL) / frames);
    out.rightNonzeroPct = static_cast<int>((rNonzero * 100UL) / frames);
    out.leftOk = (out.leftNonzeroPct > 10 && out.leftRmsDbfs > -78.0f);
    out.rightOk = (out.rightNonzeroPct > 10 && out.rightRmsDbfs > -78.0f);
    if (out.leftOk && out.rightOk) out.status = "both_ok";
    else if (out.leftOk) out.status = "left_only";
    else if (out.rightOk) out.status = "right_only";
    else out.status = "no_signal";
    return true;
  }

  bool streamStereoWav(WiFiClient& client, uint8_t seconds, float gain, uint32_t* outFramesSent = nullptr) {
    if (outFramesSent) *outFramesSent = 0;
    if (!reinitSlotMode(true) || !ensureEnabled()) {
      (void)reinitSlotMode(false);
      return false;
    }
    seconds = constrain(seconds, static_cast<uint8_t>(1), static_cast<uint8_t>(15));
    gain = constrain(gain, 1.0f, 16.0f);

    const uint32_t totalFrames = static_cast<uint32_t>(seconds) * MIC_SAMPLE_RATE;
    const uint32_t dataBytes = totalFrames * 4UL;  // 2 channels x 16-bit
    const uint32_t totalBytes = 44UL + dataBytes;

    client.setNoDelay(true);

    char hdrHttp[240];
    snprintf(
        hdrHttp, sizeof(hdrHttp),
        "HTTP/1.1 200 OK\r\n"
        "Content-Type: audio/wav\r\n"
        "Content-Length: %lu\r\n"
        "Content-Disposition: inline; filename=\"armory_stereo.wav\"\r\n"
        "Cache-Control: no-store\r\n"
        "Connection: close\r\n\r\n",
        static_cast<unsigned long>(totalBytes));
    client.print(hdrHttp);

    uint8_t wav[44] = {
        'R', 'I', 'F', 'F', 0, 0, 0, 0,
        'W', 'A', 'V', 'E', 'f', 'm', 't', ' ',
        16,  0,   0,   0,   1, 0, 2, 0,
        0,   0,   0,   0,   0, 0, 0, 0,
        4,   0,   16,  0,   'd', 'a', 't', 'a',
        0,   0,   0,   0
    };
    const uint32_t riffSize = 36UL + dataBytes;
    const uint32_t byteRate = MIC_SAMPLE_RATE * 4UL;
    memcpy(wav + 4, &riffSize, 4);
    memcpy(wav + 24, &MIC_SAMPLE_RATE, 4);
    memcpy(wav + 28, &byteRate, 4);
    memcpy(wav + 40, &dataBytes, 4);
    if (client.write(wav, sizeof(wav)) != sizeof(wav)) {
      (void)reinitSlotMode(false);
      lastUseMs_ = millis();
      return false;
    }

    int32_t rawBuf[256];
    int16_t pcmBuf[256];
    uint32_t sentFrames = 0;
    while (sentFrames < totalFrames && client.connected()) {
      const size_t wantFrames = min<size_t>(128, totalFrames - sentFrames);
      size_t bytesRead = 0;
      esp_err_t err = i2s_channel_read(rxChan_, rawBuf, wantFrames * 2U * sizeof(int32_t), &bytesRead, 250);
      if (err != ESP_OK || bytesRead == 0) {
        yield();
        continue;
      }
      const size_t nFrames = (bytesRead / sizeof(int32_t)) / 2U;
      for (size_t i = 0; i < nFrames; ++i) {
        pcmBuf[2U * i] = convertSampleCh(rawBuf[2U * i], gain, hpXL_, hpYL_);
        pcmBuf[2U * i + 1U] = convertSampleCh(rawBuf[2U * i + 1U], gain, hpXR_, hpYR_);
      }
      const size_t outBytes = nFrames * 2U * sizeof(int16_t);
      const size_t written = client.write(reinterpret_cast<const uint8_t*>(pcmBuf), outBytes);
      if (written == 0) break;
      sentFrames += static_cast<uint32_t>(nFrames);
      yield();
    }

    client.flush();
    (void)reinitSlotMode(false);
    lastUseMs_ = millis();
    if (outFramesSent) *outFramesSent = sentFrames;
    return sentFrames >= totalFrames;
  }

  size_t readPcmBlock(int16_t* outPcm, size_t count, float gain, uint32_t timeoutMs = 100) {
    if (!outPcm || count == 0 || !rxChan_) return 0;
    if (!enabled_ && !ensureEnabled()) return 0;
    gain = constrain(gain, 1.0f, 16.0f);
    int32_t rawBuf[256];
    size_t got = 0;
    while (got < count) {
      const size_t want = min<size_t>(256, count - got);
      size_t bytesRead = 0;
      esp_err_t err = i2s_channel_read(rxChan_, rawBuf, want * sizeof(int32_t), &bytesRead, timeoutMs);
      if (err != ESP_OK || bytesRead == 0) break;
      const size_t n = bytesRead / sizeof(int32_t);
      for (size_t i = 0; i < n; ++i) {
        outPcm[got + i] = convertSample(rawBuf[i], gain);
      }
      got += n;
    }
    lastUseMs_ = millis();
    return got;
  }

  // Non-blocking read for continuous Always-Hot Mic mode (never delays button polling).
  size_t readPcmAvailable(int16_t* outPcm, size_t maxCount, float gain) {
    if (!outPcm || maxCount == 0 || !rxChan_) return 0;
    if (!enabled_ && !ensureEnabled()) return 0;
    gain = constrain(gain, 1.0f, 16.0f);
    int32_t rawBuf[128];
    const size_t want = min<size_t>(128, maxCount);
    size_t bytesRead = 0;
    if (i2s_channel_read(rxChan_, rawBuf, want * sizeof(int32_t), &bytesRead, 0) != ESP_OK || bytesRead == 0) {
      return 0;
    }
    const size_t n = bytesRead / sizeof(int32_t);
    for (size_t i = 0; i < n; ++i) {
      outPcm[i] = convertSample(rawBuf[i], gain);
    }
    lastUseMs_ = millis();
    return n;
  }

 private:
  inline int16_t convertSampleCh(int32_t raw32, float gain, float& hpX, float& hpY) {
    // Preserve full 24-bit INMP441 precision ([31:8]) prior to DC-blocker HPF and digital gain.
    const float x = static_cast<float>(raw32 >> 8) * (1.0f / 256.0f);
    const float y = x - hpX + 0.992f * hpY;
    hpX = x;
    hpY = y;
    float scaled = y * gain;
    if (scaled > 26000.0f) {
      scaled = 26000.0f + 6767.0f * tanhf((scaled - 26000.0f) / 6767.0f);
    } else if (scaled < -26000.0f) {
      scaled = -26000.0f + 6767.0f * tanhf((scaled + 26000.0f) / 6767.0f);
    }
    if (scaled >= 32767.0f) return 32767;
    if (scaled <= -32768.0f) return -32768;
    return static_cast<int16_t>(lrintf(scaled));
  }

  inline int16_t convertSample(int32_t raw32, float gain) {
    return convertSampleCh(raw32, gain, hpXL_, hpYL_);
  }

  i2s_chan_handle_t rxChan_ = nullptr;
  bool stereoMode_ = false;
  bool enabled_ = false;
  bool settled_ = false;
  uint32_t enabledAtMs_ = 0;
  uint32_t lastUseMs_ = 0;
  float hpXL_ = 0.0f;
  float hpYL_ = 0.0f;
  float hpXR_ = 0.0f;
  float hpYR_ = 0.0f;
};
