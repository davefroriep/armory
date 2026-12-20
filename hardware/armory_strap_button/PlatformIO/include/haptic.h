#pragma once
#include <Arduino.h>
#include <esp_timer.h>

// =============================================================================
// ArmoryClicker Hardware-Timed Haptic Driver (1034 Coin ERM via D10 / GPIO18)
// Uses esp_timer one-shot callbacks so pulses end at exact millisecond even
// during blocking Wi-Fi/HTTP/LED/ESP-NOW loops (zero stuck-on buzzing!).
// Drives 330 ohm -> 2N2222A NPN low-side switch w/ SMA flyback diode (ES1J/M7).
// Safe on non-haptic pods (simply drives unloaded GPIO18 LOW when idle).
// =============================================================================

enum class HapticPattern : uint8_t {
  TICK = 0,         // 1x Set check: crisp 75 ms pulse (tuned for 1034 ERM spin-up)
  DOUBLE_TICK = 1,  // 2x Record toggle: 60 / 75 / 60 ms
  TRIPLE_TICK = 2,  // 3x Undo: 55 / 70 / 55 / 70 / 55 ms
  VOICE_READY = 3,  // Hold voice trigger (300 ms): firm 85 ms buzz
  CONFIRM = 4,      // Server ack: 75 ms pulse
  ERROR = 5         // Server miss/error: 140 / 80 / 140 ms
};

class HapticDriver {
 public:
  void init(int pin, bool enabled) {
    pin_ = pin;
    enabled_ = enabled;
    pinMode(pin_, OUTPUT);
    digitalWrite(pin_, LOW);
    active_ = false;
    inOnPhase_ = false;
    stepCount_ = 0;
    stepIdx_ = 0;
    if (!timer_) {
      esp_timer_create_args_t args = {};
      args.callback = &HapticDriver::onTimer;
      args.arg = this;
      args.dispatch_method = ESP_TIMER_TASK;
      args.name = "haptic";
      esp_timer_create(&args, &timer_);
    }
  }

  void setEnabled(bool enabled) {
    enabled_ = enabled;
    if (!enabled_) stop();
  }

  void setBaseMs(uint16_t ms) {
    baseMs_ = constrain(ms, static_cast<uint16_t>(40), static_cast<uint16_t>(300));
  }

  uint16_t baseMs() const { return baseMs_; }

  bool isEnabled() const { return enabled_; }
  bool isActive() const { return active_; }

  void play(HapticPattern pat, uint16_t overrideMs = 0) {
    if (!enabled_ || pin_ < 0) return;
    const uint16_t m = overrideMs
                           ? constrain(overrideMs, static_cast<uint16_t>(40), static_cast<uint16_t>(300))
                           : baseMs_;
    const uint16_t mv = min<uint16_t>(300, static_cast<uint16_t>(m + 40));
    const uint16_t me = min<uint16_t>(300, static_cast<uint16_t>(m + 60));
    switch (pat) {
      case HapticPattern::TICK:
        startSteps({{m, 0}}, 1);
        break;
      case HapticPattern::DOUBLE_TICK:
        startSteps({{m, 90}, {m, 0}}, 2);
        break;
      case HapticPattern::TRIPLE_TICK:
        startSteps({{m, 85}, {m, 85}, {m, 0}}, 3);
        break;
      case HapticPattern::VOICE_READY:
        startSteps({{mv, 0}}, 1);
        break;
      case HapticPattern::CONFIRM:
        startSteps({{m, 0}}, 1);
        break;
      case HapticPattern::ERROR:
        startSteps({{me, 95}, {me, 0}}, 2);
        break;
    }
  }

  void pulse(uint16_t ms) {
    if (!enabled_ || pin_ < 0) return;
    const uint16_t clamped = constrain(ms, static_cast<uint16_t>(20), static_cast<uint16_t>(300));
    startSteps({{clamped, 0}}, 1);
  }

  // Timing is hardware-backed via esp_timer; kept as no-op for caller compatibility.
  void update(uint32_t) {}

  void stop() {
    if (timer_) {
      esp_timer_stop(timer_);
    }
    if (pin_ >= 0) {
      digitalWrite(pin_, LOW);
    }
    active_ = false;
    inOnPhase_ = false;
    stepCount_ = 0;
    stepIdx_ = 0;
  }

  static bool parsePattern(const char* name, HapticPattern& out) {
    if (!name) return false;
    if (strcmp(name, "tick") == 0 || strcmp(name, "single") == 0 || strcmp(name, "check") == 0) {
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

  static void onTimer(void* arg) {
    static_cast<HapticDriver*>(arg)->handleTimer();
  }

  void handleTimer() {
    if (!active_ || pin_ < 0) return;

    if (inOnPhase_) {
      digitalWrite(pin_, LOW);
      const uint16_t offMs = steps_[stepIdx_].offMs;
      if (offMs > 0 && (stepIdx_ + 1) < stepCount_) {
        inOnPhase_ = false;
        if (timer_) esp_timer_start_once(timer_, static_cast<uint64_t>(offMs) * 1000ULL);
      } else if ((stepIdx_ + 1) < stepCount_) {
        stepIdx_ = static_cast<uint8_t>(stepIdx_ + 1);
        digitalWrite(pin_, HIGH);
        if (timer_) esp_timer_start_once(timer_, static_cast<uint64_t>(steps_[stepIdx_].onMs) * 1000ULL);
      } else {
        active_ = false;
      }
    } else {
      stepIdx_ = static_cast<uint8_t>(stepIdx_ + 1);
      if (stepIdx_ < stepCount_) {
        inOnPhase_ = true;
        digitalWrite(pin_, HIGH);
        if (timer_) esp_timer_start_once(timer_, static_cast<uint64_t>(steps_[stepIdx_].onMs) * 1000ULL);
      } else {
        active_ = false;
      }
    }
  }

  void startSteps(std::initializer_list<Step> seq, uint8_t count) {
    if (timer_) {
      esp_timer_stop(timer_);
    }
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
    if (timer_) {
      esp_timer_start_once(timer_, static_cast<uint64_t>(steps_[0].onMs) * 1000ULL);
    }
  }

  esp_timer_handle_t timer_ = nullptr;
  int pin_ = -1;
  bool enabled_ = true;
  uint16_t baseMs_ = 110;
  volatile bool active_ = false;
  volatile bool inOnPhase_ = false;
  Step steps_[4] = {};
  volatile uint8_t stepCount_ = 0;
  volatile uint8_t stepIdx_ = 0;
};
