#pragma once
#include <Arduino.h>

// =============================================================================
// ArmoryClicker Non-Blocking Haptic Driver (1034 Coin ERM via D10 / GPIO18)
// Drives 330 ohm -> 2N2222A NPN low-side switch w/ SMA flyback diode (ES1J/M7).
// Safe on non-haptic pods (simply drives unloaded GPIO18 LOW when idle).
// =============================================================================

enum class HapticPattern : uint8_t {
  TICK = 0,         // 1x Set check: crisp 40 ms pulse
  DOUBLE_TICK = 1,  // 2x Record toggle: 35 / 55 / 35 ms
  TRIPLE_TICK = 2,  // 3x Undo: 30 / 50 / 30 / 50 / 30 ms
  VOICE_READY = 3,  // Hold voice trigger (300 ms): firm 75 ms buzz
  CONFIRM = 4,      // Server ack: 55 ms pulse
  ERROR = 5         // Server miss/error: 120 / 70 / 120 ms
};

class HapticDriver {
 public:
  void init(int pin, bool enabled) {
    pin_ = pin;
    enabled_ = enabled;
    pinMode(pin_, OUTPUT);
    digitalWrite(pin_, LOW);
    active_ = false;
    stepCount_ = 0;
    stepIdx_ = 0;
  }

  void setEnabled(bool enabled) {
    enabled_ = enabled;
    if (!enabled_) stop();
  }

  bool isEnabled() const { return enabled_; }
  bool isActive() const { return active_; }

  void play(HapticPattern pat) {
    if (!enabled_ || pin_ < 0) return;
    switch (pat) {
      case HapticPattern::TICK:
        startSteps({{40, 0}}, 1);
        break;
      case HapticPattern::DOUBLE_TICK:
        startSteps({{35, 55}, {35, 0}}, 2);
        break;
      case HapticPattern::TRIPLE_TICK:
        startSteps({{30, 50}, {30, 50}, {30, 0}}, 3);
        break;
      case HapticPattern::VOICE_READY:
        startSteps({{75, 0}}, 1);
        break;
      case HapticPattern::CONFIRM:
        startSteps({{55, 0}}, 1);
        break;
      case HapticPattern::ERROR:
        startSteps({{120, 70}, {120, 0}}, 2);
        break;
    }
  }

  void pulse(uint16_t ms) {
    if (!enabled_ || pin_ < 0) return;
    const uint16_t clamped = constrain(ms, static_cast<uint16_t>(15), static_cast<uint16_t>(250));
    startSteps({{clamped, 0}}, 1);
  }

  void update(uint32_t nowMs) {
    if (!active_ || pin_ < 0) return;
    if (static_cast<int32_t>(nowMs - phaseEndMs_) < 0) return;

    if (inOnPhase_) {
      digitalWrite(pin_, LOW);
      const uint16_t offMs = steps_[stepIdx_].offMs;
      if (offMs > 0 && (stepIdx_ + 1) < stepCount_) {
        inOnPhase_ = false;
        phaseEndMs_ = nowMs + offMs;
      } else if ((stepIdx_ + 1) < stepCount_) {
        stepIdx_++;
        digitalWrite(pin_, HIGH);
        phaseEndMs_ = nowMs + steps_[stepIdx_].onMs;
      } else {
        active_ = false;
      }
    } else {
      stepIdx_++;
      if (stepIdx_ < stepCount_) {
        digitalWrite(pin_, HIGH);
        inOnPhase_ = true;
        phaseEndMs_ = nowMs + steps_[stepIdx_].onMs;
      } else {
        active_ = false;
      }
    }
  }

  void stop() {
    if (pin_ >= 0) {
      digitalWrite(pin_, LOW);
    }
    active_ = false;
    stepCount_ = 0;
    stepIdx_ = 0;
  }

  static bool parsePattern(const char* name, HapticPattern& out) {
    if (!name) return false;
    if (strcmp(name, "tick") == 0 || strcmp(name, "check") == 0) {
      out = HapticPattern::TICK;
      return true;
    }
    if (strcmp(name, "double") == 0 || strcmp(name, "record") == 0) {
      out = HapticPattern::DOUBLE_TICK;
      return true;
    }
    if (strcmp(name, "triple") == 0 || strcmp(name, "undo") == 0) {
      out = HapticPattern::TRIPLE_TICK;
      return true;
    }
    if (strcmp(name, "voice") == 0 || strcmp(name, "voice_ready") == 0) {
      out = HapticPattern::VOICE_READY;
      return true;
    }
    if (strcmp(name, "confirm") == 0 || strcmp(name, "ok") == 0) {
      out = HapticPattern::CONFIRM;
      return true;
    }
    if (strcmp(name, "error") == 0 || strcmp(name, "miss") == 0) {
      out = HapticPattern::ERROR;
      return true;
    }
    return false;
  }

 private:
  struct Step {
    uint16_t onMs;
    uint16_t offMs;
  };

  void startSteps(std::initializer_list<Step> seq, uint8_t count) {
    stepCount_ = min<uint8_t>(count, 4);
    uint8_t i = 0;
    for (const auto& s : seq) {
      if (i >= stepCount_) break;
      steps_[i++] = s;
    }
    stepIdx_ = 0;
    inOnPhase_ = true;
    active_ = true;
    digitalWrite(pin_, HIGH);
    phaseEndMs_ = millis() + steps_[0].onMs;
  }

  int pin_ = -1;
  bool enabled_ = true;
  bool active_ = false;
  bool inOnPhase_ = false;
  Step steps_[4] = {};
  uint8_t stepCount_ = 0;
  uint8_t stepIdx_ = 0;
  uint32_t phaseEndMs_ = 0;
};
