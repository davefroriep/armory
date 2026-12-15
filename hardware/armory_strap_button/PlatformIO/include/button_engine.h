#pragma once
#include <Arduino.h>
#include <stdio.h>
#include "pins_config.h"

using ActionCallback = void (*)(const char* action, uint8_t btnId, const char* gesture);

struct TapSample {
  uint32_t seq;
  uint32_t holdMs;
  uint32_t gapMs;
};

struct GestureEvent {
  uint32_t seq = 0;
  char label[20] = "None";
  char action[12] = "none";
  uint32_t decideMs = 0;
  uint32_t gapMs = 0;
  uint32_t holdMs = 0;
};

struct BtnChannel {
  uint8_t id = 1;
  int pin = PIN_BTN1;
  bool rawLast = false;
  bool stablePressed = false;
  uint32_t lastBounceMs = 0;
  uint32_t pressStartMs = 0;
  uint32_t pendingGapMs = 0;
  bool longFired = false;
  uint8_t tapCount = 0;
  uint32_t lastReleaseMs = 0;
};

class ButtonEngine {
 public:
  static constexpr size_t MAX_SAMPLES = 16;

  ButtonLayoutMode mode = DEFAULT_LAYOUT_MODE;
  uint32_t multiTapMs = MULTI_TAP_WINDOW_MS;
  uint32_t longPressMs = LONG_PRESS_MS;
  bool trainingMode = false;

  void begin(ActionCallback cb) {
    cb_ = cb;
    b1_.id = 1;
    b1_.pin = PIN_BTN1;
    pinMode(b1_.pin, INPUT_PULLUP);
    b1_.rawLast = (digitalRead(b1_.pin) == LOW);
    if (PIN_BTN2 >= 0) {
      b2_.id = 2;
      b2_.pin = PIN_BTN2;
      pinMode(b2_.pin, INPUT_PULLUP);
      b2_.rawLast = (digitalRead(b2_.pin) == LOW);
    }
  }

  uint32_t lastTouchMs() const { return lastTouchMs_; }
  uint32_t activeHoldMs(uint32_t now) const {
    return (b1_.stablePressed && !b1_.longFired && now >= b1_.pressStartMs) ? (now - b1_.pressStartMs) : 0UL;
  }
  size_t sampleCount() const { return sampleCount_; }
  const GestureEvent& lastEvent() const { return lastEvent_; }

  TapSample sampleAt(size_t idx) const {
    if (idx >= sampleCount_) return {0, 0, 0};
    const size_t start = (sampleHead_ + MAX_SAMPLES - sampleCount_) % MAX_SAMPLES;
    return samples_[(start + idx) % MAX_SAMPLES];
  }

  void clearSamples() {
    sampleCount_ = 0;
    sampleHead_ = 0;
    sampleSeq_ = 0;
    lastSampleReleaseMs_ = 0;
    snprintf(lastEvent_.label, sizeof(lastEvent_.label), "None");
    snprintf(lastEvent_.action, sizeof(lastEvent_.action), "none");
    lastEvent_.decideMs = 0;
    lastEvent_.gapMs = 0;
    lastEvent_.holdMs = 0;
  }

  // Called right after deep-sleep wake so single, double, triple, or hold wake presses all dispatch!
  void dispatchWakePress(
      uint64_t wakeMask,
      uint32_t bootCompMs = 0,
      void (*onWaitTick)() = nullptr,
      uint32_t preFirstRelMs = 0,
      uint8_t preTapCount = 0,
      uint32_t preLastRelMs = 0) {
    if (!cb_) return;
    const bool w1 = (wakeMask & (1ULL << PIN_BTN1)) != 0;
    const bool w2 = (PIN_BTN2 >= 0) && ((wakeMask & (1ULL << PIN_BTN2)) != 0);
    if (!w1 && !w2) return;

    const int wakePin = w2 && !w1 ? PIN_BTN2 : PIN_BTN1;
    const uint8_t bid = (PIN_BTN2 >= 0 && wakePin == PIN_BTN2) ? 2 : 1;
    bool isLong = false;
    uint8_t taps = (preTapCount > 0) ? min<uint8_t>(preTapCount, 3) : 1;
    uint32_t lastRel = (preLastRelMs > 0) ? preLastRelMs : millis();

    if (preFirstRelMs > 0) {
      // Button already released at least once while setup() was running
      if (preTapCount <= 1 && (preFirstRelMs + bootCompMs) >= longPressMs) {
        isLong = true;
      } else if ((mode == ButtonLayoutMode::ONE_BUTTON || bid == 2) &&
                 digitalRead(wakePin) == LOW && taps < 3) {
        // Subsequent tap already started and is still held as setup() completed
        taps++;
        uint32_t pStart = millis();
        while (digitalRead(wakePin) == LOW && (millis() - pStart) < longPressMs) {
          if (onWaitTick) onWaitTick();
          delay(4);
        }
        lastRel = millis();
      }
    } else {
      // Still held LOW entering dispatchWakePress (or no ISR data)
      while (digitalRead(wakePin) == LOW) {
        if (onWaitTick) onWaitTick();
        if ((millis() + bootCompMs) >= longPressMs) {
          isLong = true;
          break;
        }
        delay(4);
      }
      lastRel = millis();
    }

    if (!isLong && (mode == ButtonLayoutMode::ONE_BUTTON || bid == 2)) {
      while ((millis() - lastRel) < multiTapMs && taps < 3) {
        if (onWaitTick) onWaitTick();
        if (digitalRead(wakePin) == LOW) {
          delay(DEBOUNCE_MS);
          if (digitalRead(wakePin) == LOW) {
            taps++;
            uint32_t pStart = millis();
            while (digitalRead(wakePin) == LOW && (millis() - pStart) < longPressMs) {
              if (onWaitTick) onWaitTick();
              delay(4);
            }
            lastRel = millis();
            if (taps >= 3) break;
          }
        }
        delay(4);
      }
    }

    // Sync BtnChannel state BEFORE firing callback so holding wake_long into loop() never double-fires on release
    BtnChannel& ch = (bid == 2) ? b2_ : b1_;
    const bool stillLow = (digitalRead(wakePin) == LOW);
    const uint32_t syncNow = millis();
    ch.rawLast = stillLow;
    ch.stablePressed = stillLow;
    ch.lastBounceMs = syncNow;
    ch.pressStartMs = syncNow;
    ch.longFired = isLong && stillLow;
    ch.tapCount = 0;
    lastTouchMs_ = syncNow;
    if (isLong) {
      const char* act = (mode == ButtonLayoutMode::ONE_BUTTON) ? "voice" : (bid == 1 ? "undo" : "record");
      recordEvent("Long Hold", act, longPressMs, 0, longPressMs);
      cb_(act, bid, "wake_long");
      return;
    }
    if (mode == ButtonLayoutMode::ONE_BUTTON) {
      if (taps >= 3) {
        recordEvent("Triple Click", "undo", 0, 0, 0);
        cb_("undo", bid, "wake_triple");
      } else if (taps == 2) {
        recordEvent("Double Click", "record", multiTapMs, 0, 0);
        cb_("record", bid, "wake_double");
      } else {
        recordEvent("Single Click", "check", multiTapMs, 0, 0);
        cb_("check", bid, "wake_single");
      }
    } else if (bid == 1) {
      recordEvent("Single Click", "check", 0, 0, 0);
      cb_("check", 1, "wake_single");
    } else {
      const char* act = (taps == 2) ? "record" : (taps >= 3 ? "undo" : "voice");
      const char* lbl = (taps == 2) ? "Double Click" : (taps >= 3 ? "Triple Click" : "Single Click");
      recordEvent(lbl, act, taps >= 3 ? 0 : multiTapMs, 0, 0);
      cb_(act, 2, taps == 2 ? "wake_double" : "wake_single");
    }
  }

  void update(uint32_t now) {
    stepChannel(b1_, now);
    if (PIN_BTN2 >= 0) {
      stepChannel(b2_, now);
    }
  }

 private:
  ActionCallback cb_ = nullptr;
  BtnChannel b1_{};
  BtnChannel b2_{};
  TapSample samples_[MAX_SAMPLES]{};
  size_t sampleHead_ = 0;
  size_t sampleCount_ = 0;
  uint32_t sampleSeq_ = 0;
  uint32_t lastSampleReleaseMs_ = 0;
  uint32_t lastHoldMs_ = 0;
  uint32_t lastGapMs_ = 0;
  uint32_t lastTouchMs_ = 0;
  GestureEvent lastEvent_{};

  void pushSample(uint32_t holdMs, uint32_t gapMs) {
    samples_[sampleHead_] = {++sampleSeq_, holdMs, gapMs};
    sampleHead_ = (sampleHead_ + 1) % MAX_SAMPLES;
    if (sampleCount_ < MAX_SAMPLES) sampleCount_++;
    lastHoldMs_ = holdMs;
    lastGapMs_ = gapMs;
  }

  void recordEvent(const char* lbl, const char* act, uint32_t decideMs, uint32_t gapMs, uint32_t holdMs) {
    lastEvent_.seq++;
    snprintf(lastEvent_.label, sizeof(lastEvent_.label), "%s", lbl);
    snprintf(lastEvent_.action, sizeof(lastEvent_.action), "%s", act);
    lastEvent_.decideMs = decideMs;
    lastEvent_.gapMs = gapMs;
    lastEvent_.holdMs = holdMs;
  }

  bool needsDoubleWait(const BtnChannel& ch) const {
    if (mode == ButtonLayoutMode::ONE_BUTTON) return true;
    return ch.id == 2;
  }

  void emitTap(uint8_t id, uint8_t count) {
    const BtnChannel& ch = (id == 2) ? b2_ : b1_;
    const uint32_t decMs = (count >= 3 || !needsDoubleWait(ch)) ? 0UL : multiTapMs;
    if (mode == ButtonLayoutMode::ONE_BUTTON) {
      const char* lbl = (count >= 3) ? "Triple Click" : (count == 2 ? "Double Click" : "Single Click");
      const char* act = (count >= 3) ? "undo" : (count == 2 ? "record" : "check");
      recordEvent(lbl, act, decMs, lastGapMs_, lastHoldMs_);
      if (!trainingMode && cb_) cb_(act, id, count >= 3 ? "triple" : (count == 2 ? "double" : "single"));
      return;
    }
    if (id == 1) {
      recordEvent("Single Click", "check", 0, lastGapMs_, lastHoldMs_);
      if (!trainingMode && cb_) cb_("check", 1, "single");
    } else if (count >= 3) {
      recordEvent("Triple Click", "undo", 0, lastGapMs_, lastHoldMs_);
      if (!trainingMode && cb_) cb_("undo", 2, "triple");
    } else {
      const char* lbl = (count == 2) ? "Double Click" : "Single Click";
      const char* act = (count == 2) ? "record" : "voice";
      recordEvent(lbl, act, decMs, lastGapMs_, lastHoldMs_);
      if (!trainingMode && cb_) cb_(act, 2, count == 2 ? "double" : "single");
    }
  }

  void emitLong(uint8_t id) {
    const char* act = (mode == ButtonLayoutMode::ONE_BUTTON) ? "voice" : (id == 1 ? "undo" : "record");
    recordEvent("Long Hold", act, longPressMs, lastGapMs_, longPressMs);
    if (!trainingMode && cb_) cb_(act, id, "long");
  }

  void stepChannel(BtnChannel& ch, uint32_t now) {
    const bool isPressed = (digitalRead(ch.pin) == LOW);
    if (isPressed != ch.rawLast) {
      ch.rawLast = isPressed;
      ch.lastBounceMs = now;
    }

    if ((now - ch.lastBounceMs) >= DEBOUNCE_MS && isPressed != ch.stablePressed) {
      ch.stablePressed = isPressed;
      lastTouchMs_ = now;
      if (isPressed) {
        ch.pressStartMs = now;
        ch.pendingGapMs = (lastSampleReleaseMs_ > 0 && (now - lastSampleReleaseMs_) <= 2000UL)
                              ? (now - lastSampleReleaseMs_)
                              : 0UL;
        lastGapMs_ = ch.pendingGapMs;
        ch.longFired = false;
      } else {
        const uint32_t holdMs = now - ch.pressStartMs;
        pushSample(holdMs, ch.pendingGapMs);
        lastSampleReleaseMs_ = now;
        if (!ch.longFired) {
          if (!needsDoubleWait(ch)) {
            ch.tapCount = 0;
            emitTap(ch.id, 1);
          } else {
            ch.tapCount++;
            ch.lastReleaseMs = now;
            if (ch.tapCount >= 3) {
              ch.tapCount = 0;
              emitTap(ch.id, 3);
            }
          }
        }
      }
    }

    if (ch.stablePressed && !ch.longFired && (now - ch.pressStartMs) >= longPressMs) {
      ch.longFired = true;
      ch.tapCount = 0;
      emitLong(ch.id);
    }

    if (!ch.stablePressed && ch.tapCount > 0 && (now - ch.lastReleaseMs) >= multiTapMs) {
      const uint8_t count = ch.tapCount;
      ch.tapCount = 0;
      emitTap(ch.id, count);
    }
  }
};
