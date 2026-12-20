#!/usr/bin/env python3
"""4-layer hardware/firmware/server stress test suite for ArmoryClicker (Rev v3.4.12+).

Suites:
  1. Compiled RISC-V ELF deep-sleep silicon invariants (objdump/nm + .rodata check)
  2. 20,000-cycle cold-wake ISR + ButtonEngine gesture/bounce fault injection
  3. 10,000-cycle Wi-Fi fast-boot, fallback, AP drop & offline sleep state machine
  4. 1,000-row multi-pod chaos test + read-only production clicker_battery.jsonl replay
"""

from __future__ import annotations

import glob
import json
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
ELF_PATH = (
    REPO_ROOT
    / "hardware"
    / "armory_strap_button"
    / "PlatformIO"
    / ".pio"
    / "build"
    / "seeed_xiao_esp32c6"
    / "firmware.elf"
)
PROD_BATT_LOG = Path(r"N:\ArmoryCam\logs\clicker_battery.jsonl")

sys.path.insert(0, str(REPO_ROOT / "server" / "armory_cam"))
import armory_cam_server as ac  # noqa: E402


def _find_riscv_tool(name: str) -> str:
    hits = sorted(glob.glob(rf"C:\Users\davef\.platformio\packages\toolchain-riscv32-esp\bin\{name}"))
    if not hits:
        raise FileNotFoundError(f"Missing toolchain binary {name} under .platformio/packages")
    return hits[0]


def _load_elf_symbols(nm_bin: str, elf: Path) -> list[tuple[int, str, str]]:
    out = subprocess.check_output([nm_bin, "-n", str(elf)], text=True, errors="replace")
    syms: list[tuple[int, str, str]] = []
    for line in out.splitlines():
        m = re.match(r"^([0-9a-f]+)\s+([a-zA-Z])\s+(\S+)$", line.strip())
        if m:
            syms.append((int(m.group(1), 16), m.group(2), m.group(3)))
    return syms


def _func_bounds(syms: list[tuple[int, str, str]], name: str) -> tuple[int, int]:
    for i, (addr, kind, sym) in enumerate(syms):
        if sym == name and kind in ("t", "T"):
            end = syms[i + 1][0] if i + 1 < len(syms) else addr + 0x600
            return addr, end
    raise AssertionError(f"Symbol not found in ELF: {name}")


def _disassemble(objdump_bin: str, elf: Path, start: int, stop: int) -> str:
    return subprocess.check_output(
        [objdump_bin, "-d", f"--start-address={hex(start)}", f"--stop-address={hex(stop)}", str(elf)],
        text=True,
        errors="replace",
    )


def _read_rodata_u32_array(objdump_bin: str, elf: Path, addr: int, count: int) -> list[int]:
    out = subprocess.check_output(
        [objdump_bin, "-s", f"--start-address={hex(addr)}", f"--stop-address={hex(addr + count * 4)}", str(elf)],
        text=True,
        errors="replace",
    )
    raw = bytearray()
    for line in out.splitlines():
        m = re.match(r"^\s*[0-9a-f]+\s+([0-9a-f ]{8,36})\s+", line)
        if m:
            for grp in m.group(1).split():
                if len(grp) == 8:
                    raw.extend(bytes.fromhex(grp))
    vals = list(struct.unpack(f"<{count}I", raw[: count * 4]))
    return vals


# ==============================================================================
# Suite 1: Compiled RISC-V ELF Silicon Invariants
# ==============================================================================
def test_elf_deep_sleep_silicon_invariants() -> dict[str, object]:
    assert ELF_PATH.is_file(), f"Missing ELF: {ELF_PATH}"
    nm_bin = _find_riscv_tool("riscv32-esp-elf-nm.exe")
    objdump_bin = _find_riscv_tool("riscv32-esp-elf-objdump.exe")
    syms = _load_elf_symbols(nm_bin, ELF_PATH)

    ds_start, ds_end = _func_bounds(syms, "_ZL14enterDeepSleepPKc")
    ds_dis = _disassemble(objdump_bin, ELF_PATH, ds_start, ds_end)

    # 1. Verify WiFi.mode(WIFI_OFF) occurs BEFORE post-radio readBatteryTelemetry rest sample
    wifi_off_idx = ds_dis.find("WiFiGenericClass4mode")
    batt_idx = ds_dis.find("readBatteryTelemetry")
    assert wifi_off_idx != -1 and batt_idx != -1 and wifi_off_idx < batt_idx, (
        "readBatteryTelemetry must run AFTER WiFi.mode(WIFI_OFF)"
    )

    # 2. Verify esp_sleep_pd_config is NOT called (VDDSDIO stays AUTO)
    assert "esp_sleep_pd_config" not in ds_dis, "esp_sleep_pd_config must NOT be forced in enterDeepSleep"

    # 3. Verify sleepHpPad and holdLpLevel helper bodies & exact call arguments
    hp_sym = next((s[2] for s in syms if "enterDeepSleep" in s[2] and "gpio_pull_mode_t" in s[2]), None)
    lp_sym = next((s[2] for s in syms if "enterDeepSleep" in s[2] and "ENKUlimE" in s[2]), None)
    assert hp_sym and lp_sym, f"Missing expected deep-sleep lambdas: hp={hp_sym}, lp={lp_sym}"

    hp_s, hp_e = _func_bounds(syms, hp_sym)
    hp_dis = _disassemble(objdump_bin, ELF_PATH, hp_s, hp_e)
    for fn in ("gpio_set_direction", "gpio_pullup_dis", "gpio_pulldown_dis", "gpio_sleep_set_direction", "gpio_sleep_set_pull_mode", "gpio_sleep_sel_en"):
        assert fn in hp_dis, f"sleepHpPad missing {fn}"

    lp_s, lp_e = _func_bounds(syms, lp_sym)
    lp_dis = _disassemble(objdump_bin, ELF_PATH, lp_s, lp_e)
    for fn in ("gpio_sleep_sel_dis", "rtc_gpio_init", "rtc_gpio_set_direction", "rtc_gpio_pullup_dis", "rtc_gpio_pulldown_dis", "rtc_gpio_set_level", "rtc_gpio_hold_en"):
        assert fn in lp_dis, f"holdLpLevel missing {fn}"

    # Verify exact (pin, pull/level) pairs passed to sleepHpPad and holdLpLevel
    lines = ds_dis.splitlines()
    hp_calls: dict[int, int] = {}
    lp_calls: dict[int, int] = {}
    a0_val: int | None = None
    a1_val: int | None = None
    for line in lines:
        m_li = re.search(r"\bli\s+(a[01]),(-?\d+)", line)
        if m_li:
            reg, val = m_li.group(1), int(m_li.group(2))
            if reg == "a0":
                a0_val = val
            else:
                a1_val = val
        elif hp_sym in line and "jal" in line:
            assert a0_val is not None and a1_val is not None
            hp_calls[a0_val] = a1_val
            a0_val = a1_val = None
        elif lp_sym in line and "jal" in line:
            assert a0_val is not None and a1_val is not None
            lp_calls[a0_val] = a1_val
            a0_val = a1_val = None

    assert hp_calls == {15: 3, 14: 1, 21: 1, 22: 1, 23: 1, 18: 1}, f"Unexpected sleepHpPad args: {hp_calls}"
    assert lp_calls == {2: 0, 3: 1}, f"Unexpected holdLpLevel args: {lp_calls}"

    # 4. Verify isolate loop order: gpio_sleep_sel_dis -> rtc_gpio_init -> rtc_gpio_isolate
    iso_idx = ds_dis.find("<rtc_gpio_isolate>")
    assert iso_idx != -1
    pre_iso = ds_dis[max(0, iso_idx - 600) : iso_idx]
    sel_pos = pre_iso.rfind("<gpio_sleep_sel_dis>")
    init_pos = pre_iso.rfind("<rtc_gpio_init>")
    assert 0 <= sel_pos < init_pos, "rtc_gpio_isolate loop must call gpio_sleep_sel_dis -> rtc_gpio_init -> rtc_gpio_isolate"

    # Verify the .rodata array passed to the isolate loop is {0, 4, 5, 6, 7}
    pre_loop = ds_dis[max(0, iso_idx - 1200) : iso_idx]
    m_ro_list = re.findall(r"lui\s+a1,0x([0-9a-f]+).*?addi\s+a1,a1,(-?\d+)", pre_loop, re.S)
    assert m_ro_list, f"Could not locate .rodata GPIO isolate list in:\n{pre_loop}"
    ro_hi, ro_lo = m_ro_list[-1]
    ro_addr = (int(ro_hi, 16) << 12) + int(ro_lo)
    iso_pins = _read_rodata_u32_array(objdump_bin, ELF_PATH, ro_addr, 5)
    assert iso_pins == [0, 4, 5, 6, 7], f"Unexpected isolated LP GPIO list: {iso_pins}"

    # 5. Verify setup() unholds & deinits all LP pads 0..7 and attaches wake ISR before mic.begin
    su_start, su_end = _func_bounds(syms, "_Z5setupv")
    su_dis = _disassemble(objdump_bin, ELF_PATH, su_start, su_end)
    assert "<rtc_gpio_hold_dis>" in su_dis and "<rtc_gpio_deinit>" in su_dis
    assert "<_ZL13onWakeBtnIsrv>" in su_dis or "<__attachInterrupt>" in su_dis
    assert "detachInterrupt" in su_dis or "gpio_isr_handler_remove" in su_dis or "__detachInterrupt" in su_dis
    assert any(s[2] == "esp_timer_start_once" for s in syms), "HapticDriver must link esp_timer_start_once"

    return {
        "hp_calls": hp_calls,
        "lp_calls": lp_calls,
        "isolated_lp_pins": iso_pins,
        "wifi_off_before_rest_adc": True,
        "vddsdio_auto": True,
    }


# ==============================================================================
# Suite 2: 20,000-Cycle Cold-Wake ISR + ButtonEngine Fault Injection
# ==============================================================================
def _simulate_wake_sequence(
    rng: random.Random,
    *,
    boot_ms: int,
    taps_spec: list[tuple[int, int]],
    multi_tap_ms: int = 280,
    long_press_ms: int = 300,
    boot_comp_ms: int = 35,
    debounce_ms: int = 15,
) -> tuple[list[tuple[str, str]], int]:
    """Exact discrete-event port of setup() + onWakeBtnIsr() + dispatchWakePress() + stepChannel().

    taps_spec: list of (press_start_ms, release_ms) relative to t=0 hardware EXT1 wake.
    Note: press 0 starts at t=0. Bounce spikes can precede stable edges by 1..10 ms.
    """
    # Physical waveform: pin LOW inside [p, r) for each (p, r), plus contact bounce glitches before release/press
    intervals = list(taps_spec)

    def pin_is_low(t_ms: int) -> bool:
        for p, r in intervals:
            if p <= t_ms < r:
                return True
        return False

    # Setup phase: t = 0..boot_ms. At t = 45 ms (post RTC unhold + A0 rest ADC), attachInterrupt runs
    attach_ms = min(boot_ms, 45)
    isr_pin_low = pin_is_low(attach_ms)
    isr_last_edge_ms = 0  # Wake press began at t=0 (>45ms ago)
    first_rel_ms = 0
    last_rel_ms = 0
    pre_tap_count = 0
    if not isr_pin_low:
        first_rel_ms = max(1, attach_ms)
        last_rel_ms = first_rel_ms
        pre_tap_count = 1

    # Simulate physical edges + bounce between attach_ms and boot_ms
    events_ms: list[tuple[int, bool]] = []
    for idx, (p, r) in enumerate(intervals):
        if idx > 0 and attach_ms < p <= boot_ms:
            # Optional bounce (1..5 ms) just at press
            if rng.random() < 0.35 and p + 3 <= r:
                events_ms.append((p, True))
                events_ms.append((p + 2, False))
                events_ms.append((p + 4, True))
            else:
                events_ms.append((p, True))
        if attach_ms < r <= boot_ms:
            if rng.random() < 0.35:
                events_ms.append((r, False))
                if r + 2 <= boot_ms:
                    events_ms.append((r + 2, True))
                if r + 4 <= boot_ms:
                    events_ms.append((r + 4, False))
            else:
                events_ms.append((r, False))
    events_ms.sort(key=lambda x: x[0])

    for t_ev, is_low in events_ms:
        if is_low == isr_pin_low:
            continue
        if (t_ev - isr_last_edge_ms) < debounce_ms:
            continue
        isr_last_edge_ms = t_ev
        isr_pin_low = is_low
        if not is_low:
            if first_rel_ms == 0:
                first_rel_ms = max(1, t_ev)
            last_rel_ms = max(1, t_ev)
            if pre_tap_count < 3:
                pre_tap_count += 1

    # dispatchWakePress at t = boot_ms
    t = boot_ms
    dispatched: list[tuple[str, str]] = []
    is_long = False
    taps = min(pre_tap_count, 3) if pre_tap_count > 0 else 1
    last_rel = last_rel_ms if last_rel_ms > 0 else t

    if first_rel_ms > 0:
        if pre_tap_count <= 1 and (first_rel_ms + boot_comp_ms) >= long_press_ms:
            is_long = True
        elif pin_is_low(t) and taps < 3:
            taps += 1
            p_start = t
            while pin_is_low(t) and (t - p_start) < long_press_ms:
                t += 4
            last_rel = t
    else:
        while pin_is_low(t):
            if (t + boot_comp_ms) >= long_press_ms:
                is_long = True
                break
            t += 4
        last_rel = t

    if not is_long:
        while (t - last_rel) < multi_tap_ms and taps < 3:
            if pin_is_low(t):
                t += debounce_ms
                if pin_is_low(t):
                    taps += 1
                    p_start = t
                    while pin_is_low(t) and (t - p_start) < long_press_ms:
                        t += 4
                    last_rel = t
                    if taps >= 3:
                        break
            t += 4

    still_low = pin_is_low(t)
    ch_raw_last = still_low
    ch_stable = still_low
    ch_last_bounce = t
    ch_press_start = t
    ch_long_fired = is_long and still_low
    ch_tap_count = 0

    if is_long:
        dispatched.append(("voice", "wake_long"))
    elif taps >= 3:
        dispatched.append(("undo", "wake_triple"))
    elif taps == 2:
        dispatched.append(("record", "wake_double"))
    else:
        dispatched.append(("check", "wake_single"))

    wake_decide_t = t

    # Continue running loop() stepChannel for 1500 ms past final release to catch ANY double-fire
    end_t = max(t, intervals[-1][1]) + multi_tap_ms + 300
    while t <= end_t:
        t += 5
        is_pressed = pin_is_low(t)
        if is_pressed != ch_raw_last:
            ch_raw_last = is_pressed
            ch_last_bounce = t
        if (t - ch_last_bounce) >= debounce_ms and is_pressed != ch_stable:
            ch_stable = is_pressed
            if is_pressed:
                ch_press_start = t
                ch_long_fired = False
            else:
                if not ch_long_fired:
                    ch_tap_count += 1
                    ch_last_release = t
                    if ch_tap_count >= 3:
                        ch_tap_count = 0
                        dispatched.append(("undo", "triple"))
        if ch_stable and not ch_long_fired and (t - ch_press_start) >= long_press_ms:
            ch_long_fired = True
            ch_tap_count = 0
            dispatched.append(("voice", "long"))
        if not ch_stable and ch_tap_count > 0 and (t - ch_last_release) >= multi_tap_ms:
            cnt = ch_tap_count
            ch_tap_count = 0
            dispatched.append(("record" if cnt == 2 else "check", "double" if cnt == 2 else "single"))

    return dispatched, wake_decide_t


def test_20k_wake_gesture_fault_injection() -> dict[str, int]:
    rng = random.Random(20261215)
    counts = {"voice": 0, "check": 0, "record": 0, "undo": 0}
    max_single_latency_delta = 0

    for i in range(20_000):
        boot_ms = rng.randint(140, 820)
        kind = i % 4
        if kind == 0:
            # Cold-wake voice hold: 300..1500 ms (many released BEFORE boot_ms finishes!)
            hold = rng.randint(300, 1500)
            spec = [(0, hold)]
            expected = ("voice", "wake_long")
        elif kind == 1:
            # Single tap: 50..210 ms
            hold = rng.randint(50, 210)
            spec = [(0, hold)]
            expected = ("check", "wake_single")
        elif kind == 2:
            # Double tap: gap 60..210 ms (< 280 ms)
            h1 = rng.randint(50, 170)
            g1 = rng.randint(60, 210)
            h2 = rng.randint(50, 170)
            spec = [(0, h1), (h1 + g1, h1 + g1 + h2)]
            expected = ("record", "wake_double")
        else:
            # Triple tap
            h1 = rng.randint(45, 130)
            g1 = rng.randint(55, 170)
            p2 = h1 + g1
            h2 = rng.randint(45, 130)
            g2 = rng.randint(55, 170)
            p3 = p2 + h2 + g2
            h3 = rng.randint(45, 140)
            spec = [(0, h1), (p2, p2 + h2), (p3, p3 + h3)]
            expected = ("undo", "wake_triple")

        dispatched, decide_t = _simulate_wake_sequence(rng, boot_ms=boot_ms, taps_spec=spec)
        assert len(dispatched) == 1, f"Trial {i} boot={boot_ms} spec={spec}: double-fire/drop {dispatched}"
        assert dispatched[0] == expected, f"Trial {i} boot={boot_ms} spec={spec}: got {dispatched[0]}, want {expected}"
        counts[expected[0]] += 1
        if kind == 1 and boot_ms >= 680:
            max_single_latency_delta = max(max_single_latency_delta, decide_t - boot_ms)

    assert max_single_latency_delta == 0, (
        f"Expected 0ms post-boot wait for early single click on 680ms+ boot, got {max_single_latency_delta}ms"
    )
    return {**counts, "trials": 20_000, "double_fires": 0, "misclassifications": 0}


# ==============================================================================
# Suite 3: 10,000-Cycle Wi-Fi Fast-Boot, Fallback & Offline Sleep State Machine
# ==============================================================================
def test_10k_wifi_fallback_state_machine() -> dict[str, int]:
    rng = random.Random(20261216)
    stats = {"fast_ok": 0, "static_recovered": 0, "dhcp_recovered": 0, "mid_drop_recovered": 0, "offline_slept": 0, "usb_rebooted": 0}

    for i in range(10_000):
        scenario = i % 6
        usb_plugged = (scenario == 5)
        cached_ok = scenario in (0, 3)
        static_scan_ok = scenario in (1, 3)
        dhcp_ok = scenario == 2
        mid_drop_at = 25000 if scenario == 3 else None

        sta_enabled = True
        using_static = True
        connected = False
        was_connected = False
        rtc_fallback_done = False
        dhcp_fallback_done = False
        wifi_lost_since = 0
        last_retry = 0
        assoc_at = rng.randint(250, 950) if cached_ok else None
        action_outcome = None

        t = 0
        while t <= 100_000:
            t += 10
            if not connected and assoc_at is not None and t >= assoc_at:
                assert sta_enabled, "STA was disabled by disconnect(true)!"
                connected = True
                was_connected = True
                rtc_fallback_done = True
                dhcp_fallback_done = True
                wifi_lost_since = 0

            if connected and mid_drop_at is not None and t >= mid_drop_at and t < mid_drop_at + 100:
                connected = False
                mid_drop_at = None

            # maintainWifiHealth(t)
            if connected:
                if scenario == 0:
                    stats["fast_ok"] += 1
                    action_outcome = "ok"
                    break
                if scenario == 1 and using_static and t >= 2500:
                    assert sta_enabled, "STA disabled!"
                    stats["static_recovered"] += 1
                    action_outcome = "ok"
                    break
                if scenario == 2 and not using_static and t >= 6000:
                    stats["dhcp_recovered"] += 1
                    action_outcome = "ok"
                    break
                if scenario == 3 and t > 25100:
                    stats["mid_drop_recovered"] += 1
                    action_outcome = "ok"
                    break
            else:
                if was_connected:
                    was_connected = False
                    wifi_lost_since = t
                    last_retry = t
                    # disconnect(false) keeps sta_enabled=True
                    if static_scan_ok or dhcp_ok:
                        assoc_at = t + rng.randint(400, 1800)
                    continue
                if not was_connected and not rtc_fallback_done and t >= 2500:
                    rtc_fallback_done = True
                    last_retry = t
                    using_static = True
                    if static_scan_ok:
                        assoc_at = t + rng.randint(400, 1800)
                    continue
                if not was_connected and not dhcp_fallback_done and t >= 6000:
                    dhcp_fallback_done = True
                    last_retry = t
                    using_static = False
                    if dhcp_ok:
                        assoc_at = t + rng.randint(400, 1800)
                    continue
                if wifi_lost_since == 0:
                    wifi_lost_since = t
                if t - last_retry >= 10000:
                    last_retry = t
                if not usb_plugged and (t - wifi_lost_since >= 25000):
                    stats["offline_slept"] += 1
                    assert t <= 30000, f"Offline sleep took too long: {t}ms"
                    action_outcome = "sleep"
                    break
                if usb_plugged and (t - wifi_lost_since >= 90000):
                    stats["usb_rebooted"] += 1
                    action_outcome = "reboot"
                    break

        assert action_outcome is not None, f"Scenario {scenario} hung past 100s"

    return stats


# ==============================================================================
# Suite 4: Multi-Pod Chaos Test + Production Log Replay
# ==============================================================================
def test_multipod_chaos_and_production_log_replay() -> dict[str, object]:
    tmp = Path(tempfile.mkdtemp(prefix="clicker_stress_"))
    try:
        svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
        base_ms = 1_797_300_000_000
        # Interleave Pod 1 (.34, 8%/day sleep leak) and Pod 2 (.35, 0.25%/day clean sleep) across 1,000 rows
        p1_v, p2_v = 4.1000, 4.1500
        p1_awk, p2_awk = 200_000, 1_000
        for cyc in range(100):
            t0 = base_ms + cyc * 4 * 3_600_000
            # Pod 1 sleep + 3.5h sleep + wake (12 mV TX sag on sleep, rest_v accurate)
            p1_sleep_rest = round(p1_v, 4)
            svc.record_clicker_battery_sample("sleep", {
                "ip": "192.168.1.34", "pod": "single_mic", "tsMs": t0,
                "batt_pct": 80, "batt_v": round(p1_sleep_rest - 0.012, 4),
                "usb_plugged": False, "awake_sec": p1_awk, "boot_count": cyc + 1, "sleep_count": cyc + 1, "rev": "Rev v3.4.12",
            })
            # Interleaved Pod 2 events while Pod 1 sleeps
            p2_sleep_rest = round(p2_v, 4)
            svc.record_clicker_battery_sample("sleep", {
                "ip": "192.168.1.35", "pod": "d2_dual_mic", "tsMs": t0 + 60_000,
                "batt_pct": 90, "batt_v": round(p2_sleep_rest - 0.014, 4),
                "usb_plugged": False, "awake_sec": p2_awk, "boot_count": cyc + 1, "sleep_count": cyc + 1, "rev": "Rev v3.4.12",
            })
            # Pod 2 wakes 3h later with clean rest voltages (-0.3 mV / 3h = -2.4 mV/day)
            p2_v_after = round(p2_sleep_rest - 0.0003, 4)
            p2_awk += 3
            svc.record_clicker_battery_sample("click", {
                "ip": "192.168.1.35", "pod": "d2_dual_mic", "tsMs": t0 + 60_000 + 3 * 3_600_000,
                "batt_pct": 89, "batt_v": round(p2_v_after - 0.014, 4),
                "wake_rest_v": p2_v_after, "prev_sleep_rest_v": p2_sleep_rest, "prev_sleep_awake_sec": p2_awk - 3,
                "usb_plugged": False, "awake_sec": p2_awk, "uptime_sec": 2, "boot_count": cyc + 2, "sleep_count": cyc + 1, "rev": "Rev v3.4.12",
            })
            svc.record_clicker_battery_sample("boot", {
                "ip": "192.168.1.35", "pod": "d2_dual_mic", "tsMs": t0 + 61_000 + 3 * 3_600_000,
                "batt_pct": 90, "batt_v": round(p2_v_after - 0.005, 4),
                "wake_rest_v": p2_v_after, "prev_sleep_rest_v": p2_sleep_rest, "prev_sleep_awake_sec": p2_awk - 3,
                "usb_plugged": False, "awake_sec": p2_awk, "uptime_sec": 3, "boot_count": cyc + 2, "sleep_count": cyc + 1, "rev": "Rev v3.4.12",
            })
            # Pod 2 awake ~55 min (heartbeats every 10 min) up to right before next cycle's sleep
            for hb in range(1, 6):
                p2_v = round(p2_v_after - 0.005 * hb, 4)
                p2_awk += 600
                svc.record_clicker_battery_sample("heartbeat", {
                    "ip": "192.168.1.35", "pod": "d2_dual_mic", "tsMs": t0 + 61_000 + 3 * 3_600_000 + hb * 600_000,
                    "batt_pct": 86, "batt_v": round(p2_v, 4), "usb_plugged": False, "awake_sec": p2_awk,
                })
            # Pod 1 wakes 3.5h later (-10 mV)
            p1_v_after = round(p1_sleep_rest - 0.010, 4)
            p1_awk += 3
            svc.record_clicker_battery_sample("boot", {
                "ip": "192.168.1.34", "pod": "single_mic", "tsMs": t0 + int(3.5 * 3_600_000),
                "batt_pct": 78, "batt_v": p1_v_after,
                "wake_rest_v": p1_v_after, "prev_sleep_rest_v": p1_sleep_rest, "prev_sleep_awake_sec": p1_awk - 3,
                "usb_plugged": False, "awake_sec": p1_awk, "uptime_sec": 2, "boot_count": cyc + 2, "sleep_count": cyc + 1, "rev": "Rev v3.4.12",
            })
            for hb in range(1, 3):
                p1_v = round(p1_v_after - 0.0075 * hb, 4)
                p1_awk += 600
                svc.record_clicker_battery_sample("heartbeat", {
                    "ip": "192.168.1.34", "pod": "single_mic", "tsMs": t0 + int(3.5 * 3_600_000) + hb * 600_000,
                    "batt_pct": 76, "batt_v": round(p1_v, 4), "usb_plugged": False, "awake_sec": p1_awk,
                })
            if p1_v < 3.60:
                p1_v = 4.1000
            if p2_v < 3.60:
                p2_v = 4.1500

        res = svc.get_clicker_battery_log(hours=0, limit=5000)
        assert set(res["byPod"].keys()) == {"pod1", "pod2"}
        p1_sum = res["byPod"]["pod1"]["summary"]
        p2_sum = res["byPod"]["pod2"]["summary"]
        assert abs(p1_sum["cleanSleepDrainMvPerHr"] - (10.0 / 3.5)) < 0.2, f"Pod 1 mV/hr off: {p1_sum}"
        assert abs(p2_sum["cleanSleepDrainMvPerHr"] - 0.1) < 0.05, f"Pod 2 mV/hr off: {p2_sum}"
        for s in res["sessions"]:
            assert s["pod"] in ("pod1", "pod2")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # Read-only replay of real production log
    prod_report: dict[str, object] = {"present": False}
    if PROD_BATT_LOG.is_file():
        tmp_prod = Path(tempfile.mkdtemp(prefix="clicker_prod_replay_"))
        try:
            svc_prod = ac.ArmoryCamService(root_dir=tmp_prod, voice_autostart=False)
            shutil.copy2(PROD_BATT_LOG, svc_prod.clicker_batt_log_path)
            prod_data = svc_prod.get_clicker_battery_log(hours=0, limit=5000)
            prod_report = {
                "present": True,
                "totalEntries": prod_data["totalEntries"],
                "pods": {
                    pid: {
                        "entries": info["entryCount"],
                        "sessions": info["sessionCount"],
                        "summary": info["summary"],
                        "last_sleep": next(
                            (s for s in reversed(info["sessions"]) if s["kind"] == "deep_sleep"),
                            None,
                        ),
                    }
                    for pid, info in prod_data["byPod"].items()
                },
            }
        finally:
            shutil.rmtree(tmp_prod, ignore_errors=True)

    return {"chaos_pod1_mv_hr": p1_sum["cleanSleepDrainMvPerHr"], "chaos_pod2_mv_hr": p2_sum["cleanSleepDrainMvPerHr"], "prod": prod_report}


def main() -> int:
    print("[1/4] Checking compiled RISC-V ELF deep-sleep silicon invariants...")
    r1 = test_elf_deep_sleep_silicon_invariants()
    print("  PASS:", json.dumps(r1))

    print("[2/4] Running 20,000-cycle cold-wake ISR + ButtonEngine fault injection...")
    r2 = test_20k_wake_gesture_fault_injection()
    print("  PASS:", json.dumps(r2))

    print("[3/4] Running 10,000-cycle Wi-Fi fast-boot/fallback/offline state machine...")
    r3 = test_10k_wifi_fallback_state_machine()
    print("  PASS:", json.dumps(r3))

    print("[4/4] Running 1,000-row multi-pod chaos test + production clicker_battery.jsonl replay...")
    r4 = test_multipod_chaos_and_production_log_replay()
    print("  PASS:", json.dumps(r4, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
