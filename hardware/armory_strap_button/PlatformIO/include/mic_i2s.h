#pragma once
#include <Arduino.h>
#include <WiFiClient.h>
#include <driver/i2s_std.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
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
  bool begin(bool stereo = false, bool setDefault = true) {
    if (setDefault) defaultStereo_ = stereo;
    if (rxChan_ && stereoMode_ == stereo) return true;
    if (rxChan_) end();

    i2s_chan_config_t chanCfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    chanCfg.dma_desc_num = 8;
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
    hpXL_ = hpYL_ = hpXR_ = hpYR_ = 0;
    return true;
  }

  bool reinitSlotMode(bool stereo) {
    if (rxChan_ && stereoMode_ == stereo) return true;
    stopRingCapture();
    end();
    return begin(stereo, false);
  }

  void end() {
    stopRingCapture();
    if (!rxChan_) return;
    disableNow();
    i2s_del_channel(rxChan_);
    rxChan_ = nullptr;
  }

  bool isReady() const { return rxChan_ != nullptr; }
  uint32_t lastRingOverruns() const { return lastRingOverruns_; }

  // Non-blocking I2S pre-warm during button hold so INMP441 & DC blocker settle before trigger fires.
  bool prewarm() {
    if (!rxChan_) return false;
    if (!enabled_) {
      if (i2s_channel_enable(rxChan_) != ESP_OK) return false;
      enabled_ = true;
      settled_ = false;
      hpXL_ = hpYL_ = hpXR_ = hpYR_ = 0;
      enabledAtMs_ = millis();
    }
    lastUseMs_ = millis();
    return true;
  }

  void pumpWarmup() {
    if (!rxChan_ || !enabled_ || settled_ || ringRunning_) return;
    int32_t settleBuf[256];
    for (int iter = 0; iter < 4; ++iter) {
      size_t bytesRead = 0;
      if (i2s_channel_read(rxChan_, settleBuf, sizeof(settleBuf), &bytesRead, 0) != ESP_OK || bytesRead == 0) {
        break;
      }
      const size_t n = bytesRead / sizeof(int32_t);
      if (stereoMode_) {
        const size_t nFrames = n / 2U;
        for (size_t i = 0; i < nFrames; ++i) {
          (void)convertSampleCh(settleBuf[2U * i], 256, hpXL_, hpYL_);
          (void)convertSampleCh(settleBuf[2U * i + 1U], 256, hpXR_, hpYR_);
        }
      } else {
        for (size_t i = 0; i < n; ++i) {
          (void)convertSampleCh(settleBuf[i], 256, hpXL_, hpYL_);
        }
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
        if (stereoMode_) {
          const size_t nFrames = n / 2U;
          for (size_t i = 0; i < nFrames; ++i) {
            (void)convertSampleCh(settleBuf[2U * i], 256, hpXL_, hpYL_);
            (void)convertSampleCh(settleBuf[2U * i + 1U], 256, hpXR_, hpYR_);
          }
        } else {
          for (size_t i = 0; i < n; ++i) {
            (void)convertSampleCh(settleBuf[i], 256, hpXL_, hpYL_);
          }
        }
      }
      lastUseMs_ = millis();
      return true;
    }

    if (!enabled_) {
      if (i2s_channel_enable(rxChan_) != ESP_OK) return false;
      enabled_ = true;
      settled_ = false;
      hpXL_ = hpYL_ = hpXR_ = hpYR_ = 0;
      enabledAtMs_ = millis();
    }

    // Finish remaining ~100 ms (1600 frames) while INMP441 wakes & DC blocker settles
    const uint32_t elapsedMs = millis() - enabledAtMs_;
    const uint32_t needFrames = (elapsedMs >= 100UL) ? 0UL : ((100UL - elapsedMs) * MIC_SAMPLE_RATE) / 1000UL;
    uint32_t discarded = 0;
    while (discarded < needFrames) {
      size_t bytesRead = 0;
      esp_err_t err = i2s_channel_read(rxChan_, settleBuf, sizeof(settleBuf), &bytesRead, 200);
      if (err != ESP_OK || bytesRead == 0) break;
      const size_t n = bytesRead / sizeof(int32_t);
      if (stereoMode_) {
        const size_t nFrames = n / 2U;
        for (size_t i = 0; i < nFrames; ++i) {
          (void)convertSampleCh(settleBuf[2U * i], 256, hpXL_, hpYL_);
          (void)convertSampleCh(settleBuf[2U * i + 1U], 256, hpXR_, hpYR_);
        }
        discarded += nFrames;
      } else {
        for (size_t i = 0; i < n; ++i) {
          (void)convertSampleCh(settleBuf[i], 256, hpXL_, hpYL_);
        }
        discarded += n;
      }
    }
    settled_ = true;
    lastUseMs_ = millis();
    return true;
  }

  void disableNow() {
    stopRingCapture();
    if (rxChan_ && enabled_) {
      i2s_channel_disable(rxChan_);
      enabled_ = false;
      settled_ = false;
    }
  }

  void tickIdle(uint32_t now) {
    if (enabled_ && !ringRunning_ && now >= lastUseMs_ && (now - lastUseMs_) >= 3000UL) {
      disableNow();
    }
  }

  bool startRingCapture(float gain, bool stereo = false) {
    if (!rxChan_) return false;
    const float clampedGain = constrain(gain, 1.0f, 16.0f);
    if (ringRunning_ && ringTask_ != nullptr && ringStereo_ == stereo) {
      ringGain_ = clampedGain;
      lastUseMs_ = millis();
      return true;
    }
    stopRingCapture();
    if (!reinitSlotMode(stereo) || !ensureEnabled()) return false;
    portENTER_CRITICAL(&ringMux_);
    ringHead_ = 0;
    ringTail_ = 0;
    ringOverruns_ = 0;
    ringStereo_ = stereo;
    ringStreaming_ = false;
    ringStopReq_ = false;
    ringGain_ = clampedGain;
    ringRunning_ = true;
    portEXIT_CRITICAL(&ringMux_);
    lastRingOverruns_ = 0;

    BaseType_t ok = xTaskCreate(
        ringCaptureTaskTrampoline,
        "mic_ring",
        4096,
        this,
        4,
        &ringTask_);
    if (ok != pdPASS) {
      ringTask_ = nullptr;
      portENTER_CRITICAL(&ringMux_);
      ringRunning_ = false;
      portEXIT_CRITICAL(&ringMux_);
      return false;
    }
    lastUseMs_ = millis();
    return true;
  }

  void stopRingCapture() {
    if (!ringRunning_ && ringTask_ == nullptr) return;
    ringStopReq_ = true;
    const uint32_t t0 = millis();
    while (ringTask_ != nullptr && (millis() - t0) < 350UL) {
      delay(2);
    }
    portENTER_CRITICAL(&ringMux_);
    lastRingOverruns_ = ringOverruns_;
    ringRunning_ = false;
    ringStreaming_ = false;
    portEXIT_CRITICAL(&ringMux_);
    lastUseMs_ = millis();
  }

  bool sampleLevel(MicLevelReport& out, float gain = static_cast<float>(DEFAULT_MIC_GAIN), uint32_t windowMs = 40) {
    out = MicLevelReport{};
    stopRingCapture();
    if (!ensureEnabled()) {
      out.status = "not_ready";
      return false;
    }
    gain = constrain(gain, 1.0f, 16.0f);
    const int32_t gainQ8 = gainToQ8(gain);

    const uint32_t targetSamples = max(256UL, (windowMs * MIC_SAMPLE_RATE) / 1000UL);
    int32_t rawBuf[256];
    uint32_t total = 0;
    uint32_t nonzeroCount = 0;
    uint32_t railCount = 0;
    double sumSq = 0.0;
    int32_t peakAbs = 0;
    int32_t lastRaw = 0;

    while (total < targetSamples) {
      const size_t wantSamples = stereoMode_
          ? min<size_t>(128, targetSamples - total) * 2U
          : min<size_t>(256, targetSamples - total);
      size_t bytesRead = 0;
      if (i2s_channel_read(rxChan_, rawBuf, wantSamples * sizeof(int32_t), &bytesRead, 200) != ESP_OK || bytesRead == 0) {
        break;
      }
      const size_t n = stereoMode_ ? ((bytesRead / sizeof(int32_t)) / 2U) : (bytesRead / sizeof(int32_t));
      for (size_t i = 0; i < n; ++i) {
        const int32_t r = stereoMode_ ? rawBuf[2U * i] : rawBuf[i];
        lastRaw = r;
        if (r != 0) ++nonzeroCount;
        if (r == -1 || r == INT32_MAX || r == INT32_MIN) ++railCount;
        const int16_t s = convertSampleCh(r, gainQ8, hpXL_, hpYL_);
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

  bool streamWav(
      WiFiClient& client,
      uint8_t seconds,
      float gain,
      uint32_t* outSamplesSent = nullptr,
      int pttBtnPin = -1,
      uint16_t pttTailMs = 0) {
    if (outSamplesSent) *outSamplesSent = 0;
    if (!rxChan_) return false;
    seconds = constrain(seconds, static_cast<uint8_t>(1), static_cast<uint8_t>(6));
    gain = constrain(gain, 1.0f, 16.0f);
    const bool truePtt = (pttBtnPin >= 0 && pttTailMs > 0);

    const bool wasPreStarted = ringRunning_ && !ringStereo_;
    if (wasPreStarted) {
      // Keep up to 350 ms of pre-roll captured during button hold / HTTP POST so first words never clip.
      static constexpr uint32_t PRE_ROLL_KEEP = 5600UL;
      portENTER_CRITICAL(&ringMux_);
      const uint32_t avail = ringHead_ - ringTail_;
      if (avail > PRE_ROLL_KEEP) {
        ringTail_ = ringHead_ - PRE_ROLL_KEEP;
      }
      ringOverruns_ = 0;
      ringGain_ = gain;
      ringStreaming_ = true;
      portEXIT_CRITICAL(&ringMux_);
    } else {
      if (!startRingCapture(gain)) return false;
      portENTER_CRITICAL(&ringMux_);
      ringStreaming_ = true;
      portEXIT_CRITICAL(&ringMux_);
    }

    const uint32_t totalSamples = static_cast<uint32_t>(seconds) * MIC_SAMPLE_RATE;
    const uint32_t dataBytes = totalSamples * sizeof(int16_t);
    const uint32_t totalBytes = 44UL + dataBytes;

    client.setNoDelay(true);

    char hdrHttp[240];
    if (truePtt) {
      snprintf(
          hdrHttp, sizeof(hdrHttp),
          "HTTP/1.1 200 OK\r\n"
          "Content-Type: audio/wav\r\n"
          "Content-Disposition: inline; filename=\"armory_mic.wav\"\r\n"
          "Cache-Control: no-store\r\n"
          "Connection: close\r\n\r\n");
    } else {
      snprintf(
          hdrHttp, sizeof(hdrHttp),
          "HTTP/1.1 200 OK\r\n"
          "Content-Type: audio/wav\r\n"
          "Content-Length: %lu\r\n"
          "Content-Disposition: inline; filename=\"armory_mic.wav\"\r\n"
          "Cache-Control: no-store\r\n"
          "Connection: close\r\n\r\n",
          static_cast<unsigned long>(totalBytes));
    }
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
    if (!writeAll(client, wav, sizeof(wav), 1500UL)) {
      stopRingCapture();
      lastUseMs_ = millis();
      return false;
    }

    int16_t pcmBuf[718];
    uint32_t sent = 0;
    uint32_t highSinceMs = 0UL;
    uint32_t releaseAtMs = (truePtt && digitalRead(pttBtnPin) == HIGH) ? millis() : 0UL;
    bool tailFreezeDone = false;
    uint32_t drainDeadlineMs = 0UL;
    const uint32_t streamDeadline = millis() + (static_cast<uint32_t>(seconds) * 1000UL) + 4000UL;
    while (sent < totalSamples && millis() < streamDeadline) {
      if (truePtt && releaseAtMs == 0UL) {
        if (digitalRead(pttBtnPin) == HIGH) {
          const uint32_t nowPtt = millis();
          if (highSinceMs == 0UL) highSinceMs = nowPtt;
          else if ((nowPtt - highSinceMs) >= 15UL) releaseAtMs = nowPtt;
        } else {
          highSinceMs = 0UL;
        }
      }
      const bool tailExpired = truePtt && releaseAtMs > 0UL && (millis() - releaseAtMs) >= pttTailMs;
      if (tailExpired && !tailFreezeDone) {
        tailFreezeDone = true;
        ringStopReq_ = true;  // freeze capture at release + pttTailMs, then drain remaining buffered speech
        drainDeadlineMs = millis() + 600UL;
      }

      uint32_t popCount = 0;
      portENTER_CRITICAL(&ringMux_);
      const uint32_t avail = ringHead_ - ringTail_;
      popCount = min<uint32_t>(718U, min<uint32_t>(avail, totalSamples - sent));
      for (uint32_t i = 0; i < popCount; ++i) {
        pcmBuf[i] = ringBuf_[(ringTail_ + i) & RING_MASK];
      }
      ringTail_ = ringTail_ + popCount;
      portEXIT_CRITICAL(&ringMux_);

      if (popCount == 0) {
        if (tailExpired || tailFreezeDone) break;
        if (!client.connected()) break;
        delay(2);
        continue;
      }

      const size_t outBytes = popCount * sizeof(int16_t);
      size_t bytesWritten = 0;
      const bool ok = writeAll(client, reinterpret_cast<const uint8_t*>(pcmBuf), outBytes, 1500UL, &bytesWritten);
      sent += static_cast<uint32_t>(bytesWritten / sizeof(int16_t));
      lastUseMs_ = millis();
      if (!ok) break;
      if (tailFreezeDone && millis() >= drainDeadlineMs) break;
      yield();
    }

    client.flush();
    stopRingCapture();
    if (!defaultStereo_) {
      (void)reinitSlotMode(false);
    }
    lastUseMs_ = millis();
    if (outSamplesSent) *outSamplesSent = sent;
    return truePtt ? (sent > 0) : (sent >= totalSamples);
  }

  bool sampleStereoLevel(
      StereoMicLevelReport& out,
      float gain = static_cast<float>(DEFAULT_MIC_GAIN),
      uint32_t windowMs = 60) {
    out = StereoMicLevelReport{};
    stopRingCapture();
    if (!reinitSlotMode(true)) {
      out.status = "not_ready";
      (void)reinitSlotMode(defaultStereo_);
      return false;
    }
    if (!ensureEnabled()) {
      out.status = "not_ready";
      (void)reinitSlotMode(defaultStereo_);
      return false;
    }
    gain = constrain(gain, 1.0f, 16.0f);
    const int32_t gainQ8 = gainToQ8(gain);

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
        const int16_t sl = convertSampleCh(rl, gainQ8, hpXL_, hpYL_);
        const int16_t sr = convertSampleCh(rr, gainQ8, hpXR_, hpYR_);
        const int32_t al = sl < 0 ? -static_cast<int32_t>(sl) : static_cast<int32_t>(sl);
        const int32_t ar = sr < 0 ? -static_cast<int32_t>(sr) : static_cast<int32_t>(sr);
        if (al > lPeakAbs) lPeakAbs = al;
        if (ar > rPeakAbs) rPeakAbs = ar;
        lSumSq += static_cast<double>(sl) * static_cast<double>(sl);
        rSumSq += static_cast<double>(sr) * static_cast<double>(sr);
      }
      frames += nFrames;
    }

    (void)reinitSlotMode(defaultStereo_);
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

  bool streamStereoWav(
      WiFiClient& client,
      uint8_t seconds,
      float gain,
      uint32_t* outFramesSent = nullptr,
      int pttBtnPin = -1,
      uint16_t pttTailMs = 0) {
    if (outFramesSent) *outFramesSent = 0;
    if (!rxChan_) return false;
    seconds = constrain(seconds, static_cast<uint8_t>(1), static_cast<uint8_t>(15));
    gain = constrain(gain, 1.0f, 16.0f);
    const bool truePtt = (pttBtnPin >= 0 && pttTailMs > 0);

    const bool wasPreStarted = ringRunning_ && ringStereo_;
    if (wasPreStarted) {
      // Keep up to 350 ms (5600 stereo L/R frames = 11200 int16_t samples) pre-roll captured during hold/POST.
      static constexpr uint32_t PRE_ROLL_KEEP_SAMPLES = 5600UL * 2UL;
      portENTER_CRITICAL(&ringMux_);
      const uint32_t avail = ringHead_ - ringTail_;
      if (avail > PRE_ROLL_KEEP_SAMPLES) {
        ringTail_ = (ringHead_ - PRE_ROLL_KEEP_SAMPLES) & ~1UL;
      } else {
        ringTail_ = ringTail_ + (avail & 1UL);
      }
      ringOverruns_ = 0;
      ringGain_ = gain;
      ringStreaming_ = true;
      portEXIT_CRITICAL(&ringMux_);
    } else {
      if (!startRingCapture(gain, true)) {
        if (!defaultStereo_) (void)reinitSlotMode(false);
        return false;
      }
      portENTER_CRITICAL(&ringMux_);
      ringStreaming_ = true;
      portEXIT_CRITICAL(&ringMux_);
    }

    const uint32_t totalFrames = static_cast<uint32_t>(seconds) * MIC_SAMPLE_RATE;
    const uint32_t totalSamples = totalFrames * 2UL;
    const uint32_t dataBytes = totalFrames * 4UL;  // 2 channels x 16-bit
    const uint32_t totalBytes = 44UL + dataBytes;

    client.setNoDelay(true);

    char hdrHttp[240];
    if (truePtt) {
      snprintf(
          hdrHttp, sizeof(hdrHttp),
          "HTTP/1.1 200 OK\r\n"
          "Content-Type: audio/wav\r\n"
          "Content-Disposition: inline; filename=\"armory_stereo.wav\"\r\n"
          "Cache-Control: no-store\r\n"
          "Connection: close\r\n\r\n");
    } else {
      snprintf(
          hdrHttp, sizeof(hdrHttp),
          "HTTP/1.1 200 OK\r\n"
          "Content-Type: audio/wav\r\n"
          "Content-Length: %lu\r\n"
          "Content-Disposition: inline; filename=\"armory_stereo.wav\"\r\n"
          "Cache-Control: no-store\r\n"
          "Connection: close\r\n\r\n",
          static_cast<unsigned long>(totalBytes));
    }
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
    if (!writeAll(client, wav, sizeof(wav), 1500UL)) {
      stopRingCapture();
      if (!defaultStereo_) (void)reinitSlotMode(false);
      lastUseMs_ = millis();
      return false;
    }

    int16_t pcmBuf[718];
    uint32_t sentSamples = 0;
    uint32_t highSinceMs = 0UL;
    uint32_t releaseAtMs = (truePtt && digitalRead(pttBtnPin) == HIGH) ? millis() : 0UL;
    bool tailFreezeDone = false;
    uint32_t drainDeadlineMs = 0UL;
    const uint32_t streamDeadline = millis() + (static_cast<uint32_t>(seconds) * 1000UL) + 4000UL;
    while (sentSamples < totalSamples && millis() < streamDeadline) {
      if (truePtt && releaseAtMs == 0UL) {
        if (digitalRead(pttBtnPin) == HIGH) {
          const uint32_t nowPtt = millis();
          if (highSinceMs == 0UL) highSinceMs = nowPtt;
          else if ((nowPtt - highSinceMs) >= 15UL) releaseAtMs = nowPtt;
        } else {
          highSinceMs = 0UL;
        }
      }
      const bool tailExpired = truePtt && releaseAtMs > 0UL && (millis() - releaseAtMs) >= pttTailMs;
      if (tailExpired && !tailFreezeDone) {
        tailFreezeDone = true;
        ringStopReq_ = true;  // freeze capture at release + pttTailMs, then drain remaining buffered speech
        drainDeadlineMs = millis() + 600UL;
      }

      uint32_t popCount = 0;
      portENTER_CRITICAL(&ringMux_);
      const uint32_t availEven = (ringHead_ - ringTail_) & ~1UL;
      popCount = min<uint32_t>(718U, min<uint32_t>(availEven, totalSamples - sentSamples));
      for (uint32_t i = 0; i < popCount; ++i) {
        pcmBuf[i] = ringBuf_[(ringTail_ + i) & RING_MASK];
      }
      ringTail_ = ringTail_ + popCount;
      portEXIT_CRITICAL(&ringMux_);

      if (popCount == 0) {
        if (tailExpired || tailFreezeDone) break;
        if (!client.connected()) break;
        delay(2);
        continue;
      }

      const size_t outBytes = popCount * sizeof(int16_t);
      size_t bytesWritten = 0;
      const bool ok = writeAll(client, reinterpret_cast<const uint8_t*>(pcmBuf), outBytes, 1500UL, &bytesWritten);
      sentSamples += static_cast<uint32_t>(bytesWritten / sizeof(int16_t));
      lastUseMs_ = millis();
      if (!ok) break;
      if (tailFreezeDone && millis() >= drainDeadlineMs) break;
      yield();
    }

    client.flush();
    stopRingCapture();
    if (!defaultStereo_) {
      (void)reinitSlotMode(false);
    }
    lastUseMs_ = millis();
    const uint32_t sentFrames = sentSamples / 2U;
    if (outFramesSent) *outFramesSent = sentFrames;
    return truePtt ? (sentFrames > 0) : (sentFrames >= totalFrames);
  }

  size_t readPcmBlock(int16_t* outPcm, size_t count, float gain, uint32_t timeoutMs = 100) {
    if (!outPcm || count == 0 || !rxChan_) return 0;
    if (!enabled_ && !ensureEnabled()) return 0;
    gain = constrain(gain, 1.0f, 16.0f);
    const int32_t gainQ8 = gainToQ8(gain);
    int32_t rawBuf[256];
    size_t got = 0;
    while (got < count) {
      const size_t want = stereoMode_ ? (min<size_t>(128, count - got) * 2U) : min<size_t>(256, count - got);
      size_t bytesRead = 0;
      esp_err_t err = i2s_channel_read(rxChan_, rawBuf, want * sizeof(int32_t), &bytesRead, timeoutMs);
      if (err != ESP_OK || bytesRead == 0) break;
      const size_t n = stereoMode_ ? ((bytesRead / sizeof(int32_t)) / 2U) : (bytesRead / sizeof(int32_t));
      for (size_t i = 0; i < n; ++i) {
        outPcm[got + i] = convertSampleCh(stereoMode_ ? rawBuf[2U * i] : rawBuf[i], gainQ8, hpXL_, hpYL_);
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
    const int32_t gainQ8 = gainToQ8(gain);
    int32_t rawBuf[128];
    const size_t want = stereoMode_ ? (min<size_t>(64, maxCount) * 2U) : min<size_t>(128, maxCount);
    size_t bytesRead = 0;
    if (i2s_channel_read(rxChan_, rawBuf, want * sizeof(int32_t), &bytesRead, 0) != ESP_OK || bytesRead == 0) {
      return 0;
    }
    const size_t n = stereoMode_ ? ((bytesRead / sizeof(int32_t)) / 2U) : (bytesRead / sizeof(int32_t));
    for (size_t i = 0; i < n; ++i) {
      outPcm[i] = convertSampleCh(stereoMode_ ? rawBuf[2U * i] : rawBuf[i], gainQ8, hpXL_, hpYL_);
    }
    lastUseMs_ = millis();
    return n;
  }

 private:
  static void ringCaptureTaskTrampoline(void* arg) {
    static_cast<MicI2S*>(arg)->ringCaptureTaskLoop();
  }

  void ringCaptureTaskLoop() {
    int32_t rawBuf[256];
    int16_t tmpBuf[256];
    while (!ringStopReq_ && rxChan_ != nullptr) {
      size_t bytesRead = 0;
      esp_err_t err = i2s_channel_read(rxChan_, rawBuf, sizeof(rawBuf), &bytesRead, 50);
      if (err != ESP_OK || bytesRead == 0) {
        continue;
      }
      const size_t n = bytesRead / sizeof(int32_t);
      const int32_t gainQ8 = gainToQ8(ringGain_);
      const bool stereo = ringStereo_;
      size_t outCount = 0;
      // Zero-float fixed-point DC-blocker + soft-knee limiter outside critical section so Wi-Fi/lwIP never starve.
      if (stereo) {
        const size_t nFrames = n / 2U;
        for (size_t i = 0; i < nFrames; ++i) {
          tmpBuf[2U * i] = convertSampleCh(rawBuf[2U * i], gainQ8, hpXL_, hpYL_);
          tmpBuf[2U * i + 1U] = convertSampleCh(rawBuf[2U * i + 1U], gainQ8, hpXR_, hpYR_);
        }
        outCount = nFrames * 2U;
      } else {
        for (size_t i = 0; i < n; ++i) {
          tmpBuf[i] = convertSampleCh(rawBuf[i], gainQ8, hpXL_, hpYL_);
        }
        outCount = n;
      }
      if (outCount == 0) {
        continue;
      }

      portENTER_CRITICAL(&ringMux_);
      if (stereo) {
        for (size_t i = 0; i < outCount; i += 2U) {
          if ((ringHead_ - ringTail_) > (RING_CAP - 2U)) {
            ringTail_ = ringTail_ + 2U;
            if (ringStreaming_) {
              ringOverruns_ = ringOverruns_ + 1U;
            }
          }
          ringBuf_[ringHead_ & RING_MASK] = tmpBuf[i];
          ringHead_ = ringHead_ + 1U;
          ringBuf_[ringHead_ & RING_MASK] = tmpBuf[i + 1U];
          ringHead_ = ringHead_ + 1U;
        }
      } else {
        for (size_t i = 0; i < outCount; ++i) {
          if ((ringHead_ - ringTail_) >= RING_CAP) {
            ringTail_ = ringTail_ + 1U;
            if (ringStreaming_) {
              ringOverruns_ = ringOverruns_ + 1U;
            }
          }
          ringBuf_[ringHead_ & RING_MASK] = tmpBuf[i];
          ringHead_ = ringHead_ + 1U;
        }
      }
      portEXIT_CRITICAL(&ringMux_);
    }
    ringTask_ = nullptr;
    vTaskDelete(nullptr);
  }

  static bool writeAll(
      WiFiClient& client,
      const uint8_t* data,
      size_t len,
      uint32_t stallTimeoutMs,
      size_t* outWritten = nullptr) {
    size_t total = 0;
    uint32_t lastProgMs = millis();
    while (total < len) {
      const size_t w = client.write(data + total, len - total);
      if (w > 0) {
        total += w;
        lastProgMs = millis();
      } else {
        if (!client.connected() || (millis() - lastProgMs) >= stallTimeoutMs) {
          if (outWritten) *outWritten = total;
          return false;
        }
        delay(1);
      }
    }
    if (outWritten) *outWritten = total;
    return true;
  }

  static inline int32_t gainToQ8(float gain) {
    return static_cast<int32_t>(gain * 256.0f + 0.5f);
  }

  inline int16_t convertSampleCh(int32_t raw32, int32_t gainQ8, int32_t& hpX, int32_t& hpY) {
    // Preserve full 24-bit INMP441 precision ([31:8], already Q8 relative to int16) with zero soft-float.
    const int32_t x = raw32 >> 8;
    int32_t y = x - hpX + static_cast<int32_t>((static_cast<int64_t>(hpY) * 254LL) >> 8);
    if (y > 8388607) y = 8388607;
    else if (y < -8388608) y = -8388608;
    hpX = x;
    hpY = y;
    int32_t scaled = static_cast<int32_t>((static_cast<int64_t>(y) * gainQ8) >> 16);
    if (scaled > 26000) {
      const int32_t d = scaled - 26000;
      scaled = 26000 + static_cast<int32_t>((static_cast<int64_t>(d) * 6767LL) / (d + 6767LL));
    } else if (scaled < -26000) {
      const int32_t d = -26000 - scaled;
      scaled = -26000 - static_cast<int32_t>((static_cast<int64_t>(d) * 6767LL) / (d + 6767LL));
    }
    if (scaled > 32767) return 32767;
    if (scaled < -32768) return -32768;
    return static_cast<int16_t>(scaled);
  }

  inline int16_t convertSample(int32_t raw32, float gain) {
    return convertSampleCh(raw32, gainToQ8(gain), hpXL_, hpYL_);
  }

  static constexpr uint32_t RING_CAP = 32768UL;  // 2.048s @ 16kHz (64KB SRAM)
  static constexpr uint32_t RING_MASK = RING_CAP - 1UL;
  int16_t ringBuf_[RING_CAP] = {};
  portMUX_TYPE ringMux_ = portMUX_INITIALIZER_UNLOCKED;
  volatile uint32_t ringHead_ = 0;
  volatile uint32_t ringTail_ = 0;
  volatile uint32_t ringOverruns_ = 0;
  volatile uint32_t lastRingOverruns_ = 0;
  volatile float ringGain_ = static_cast<float>(DEFAULT_MIC_GAIN);
  volatile bool ringRunning_ = false;
  volatile bool ringStereo_ = false;
  volatile bool ringStreaming_ = false;
  volatile bool ringStopReq_ = false;
  TaskHandle_t ringTask_ = nullptr;

  i2s_chan_handle_t rxChan_ = nullptr;
  bool defaultStereo_ = false;
  bool stereoMode_ = false;
  bool enabled_ = false;
  bool settled_ = false;
  uint32_t enabledAtMs_ = 0;
  uint32_t lastUseMs_ = 0;
  int32_t hpXL_ = 0;
  int32_t hpYL_ = 0;
  int32_t hpXR_ = 0;
  int32_t hpYR_ = 0;
};
