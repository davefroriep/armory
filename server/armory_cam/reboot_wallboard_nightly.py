"""Scheduled nightly reboot + clean re-sleep for Gym Fire TVs (Toshiba Wallboard .204 & Hisense 43" .230).

Runs at 04:00 AM daily via Windows Scheduled Task `ArmoryWallboard_NightlyReboot`
(`StartWhenAvailable=False` so it never triggers mid-day after an OptiPlex reboot).
Clears Fire OS launcher RAM creep and compressed `zram0` swap buildup while guaranteeing:
  - Skips cleanly if an Armory Fit workout is active (`mode != "standby"`).
  - Skips any TV whose screen is already actively ON (`Awake` + `state=ON`) before WoL.
  - Evicts stale `offline` ADB entries before connecting, catches connect timeouts cleanly,
    and detects wedged Fire OS `adbd` slots (TCP :5555 open + immediate 0-byte EOF).
  - Verifies the TV actually rebooted (TCP drop or `/proc/uptime` reset) so stale pre-reboot
    `sys.boot_completed=1` responses never trigger false-positive boot completion.
  - Pre-launches `com.froriep.armorywallboard/.WallboardActivity` on Toshiba `.204` after boot.
  - Leaves Hisense `.230` clean on Home and verifies `KEYCODE_SLEEP` (`223`) -> `Display Power: state=OFF`
    (or deep standby TCP :5555 drop after `KEYCODE_SLEEP`).
  - ALWAYS runs `adb disconnect <serial>` in `finally:` so Fire OS never enters sleep with an
    open idle ADB TCP socket (which wedges `adbd`).
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import logging
import logging.handlers
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from typing import Any

DEFAULT_HUB_STATE_URL = "http://127.0.0.1:8766/wallboard/state"
WALLBOARD_ACTIVITY = "com.froriep.armorywallboard/.WallboardActivity"
LOG_PATH = Path(r"S:\ArmoryCam\logs\wallboard_nightly_reboot.log")
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass(frozen=True)
class TvTarget:
    name: str
    host: str
    port: int
    macs: tuple[str, ...]
    launch_activity: str = ""
    settle_sec: float = 18.0
    recovery_hint: str = "power-cycle the TV once (physical power button or unplug/replug)"


DEFAULT_TARGETS: tuple[TvTarget, ...] = (
    TvTarget(
        name="Toshiba Wallboard",
        host="192.168.1.204",
        port=5555,
        macs=("08:97:98:1f:4c:2b", "08:97:98:22:59:6b"),
        launch_activity=WALLBOARD_ACTIVITY,
        settle_sec=18.0,
        recovery_hint="power-cycle the 32\" Toshiba TV once (physical power button or unplug/replug; no remote)",
    ),
    TvTarget(
        name="Hisense 43\" Main TV",
        host="192.168.1.230",
        port=5555,
        macs=("bc:09:b9:e7:35:26",),
        launch_activity="",
        settle_sec=22.0,
        recovery_hint="power-cycle the 43\" Hisense TV once",
    ),
)


def configure_log() -> logging.Logger:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    log = logging.getLogger("wallboard_nightly_reboot")
    log.setLevel(logging.INFO)
    if not log.handlers:
        fh = logging.handlers.RotatingFileHandler(LOG_PATH, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        log.addHandler(fh)
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        log.addHandler(sh)
    return log


def find_adb() -> str:
    found = shutil.which("adb")
    if found:
        return found
    for cand in (
        Path(r"C:\Users\davef\AppData\Local\Android\Sdk\platform-tools\adb.exe"),
        Path(r"C:\Users\davef\AppData\Local\Microsoft\WinGet\Links\adb.exe"),
    ):
        if cand.is_file():
            return str(cand)
    raise FileNotFoundError("adb executable not found")


def send_wol(mac: str) -> None:
    clean = re.sub(r"[^0-9a-fA-F]", "", mac)
    if len(clean) != 12:
        return
    pkt = b"\xff" * 6 + bytes.fromhex(clean) * 16
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for addr in ("255.255.255.255", "192.168.1.255"):
            try:
                s.sendto(pkt, (addr, 9))
            except Exception:
                pass
    finally:
        s.close()


def tcp_open(host: str, port: int, timeout: float = 0.8) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect((host, int(port)))
        return True
    except Exception:
        return False
    finally:
        s.close()


def probe_tcp_adbd_locked(host: str, port: int, *, connect_timeout: float = 1.0, recv_timeout: float = 0.5) -> bool:
    """Detect a Fire TV whose adbd slot is wedged (accepts TCP on :5555 then immediately EOFs 0 bytes)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.settimeout(connect_timeout)
        s.connect((host, int(port)))
        s.settimeout(recv_timeout)
        return s.recv(16) == b""
    except Exception:
        return False
    finally:
        try:
            s.close()
        except Exception:
            pass


def adb_run(adb: str, args: list[str], *, timeout: float = 10.0) -> tuple[int, str]:
    try:
        r = subprocess.run(
            [adb, *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        return int(r.returncode), (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, f"timeout after {timeout:.0f}s"
    except Exception as exc:
        return 1, str(exc)


def adb_sh(adb: str, serial: str, cmd: str, timeout: float = 12.0) -> tuple[int, str]:
    return adb_run(adb, ["-s", serial, "shell", cmd], timeout=timeout)


def adb_disconnect(adb: str, serial: str) -> None:
    """Always close idle ADB TCP sockets cleanly so Fire OS targets do not wedge adbd in sleep."""
    adb_run(adb, ["disconnect", serial], timeout=4.0)


def adb_evict(adb: str, serial: str) -> None:
    adb_run(adb, ["disconnect", serial], timeout=4.0)
    adb_run(adb, ["reconnect", "offline"], timeout=4.0)


def adb_device_state(adb: str, serial: str) -> str:
    rc, out = adb_run(adb, ["devices"], timeout=5.0)
    if rc != 0:
        return "error"
    for line in out.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[0] == serial:
            return parts[1].lower()
    return "missing"


def connect_adb(
    adb: str,
    target: TvTarget,
    *,
    log: logging.Logger,
    attempts: int = 2,
    connect_timeout: float = 10.0,
) -> tuple[bool, str, str]:
    """Evict stale entries, connect via ADB, verify `device` state, and diagnose locked adbd."""
    serial = f"{target.host}:{target.port}"
    adb_disconnect(adb, serial)
    time.sleep(0.25)

    last_detail = ""
    for attempt in range(max(1, attempts)):
        rc_c, out_c = adb_run(adb, ["connect", serial], timeout=connect_timeout)
        low = out_c.lower()
        if rc_c == 0 and f"connected to {serial.lower()}" in low and "already connected" not in low:
            st = adb_device_state(adb, serial)
            if st == "device":
                return True, "device", out_c
            if st == "unauthorized":
                return False, "unauthorized", out_c
            last_detail = f"state={st} ({out_c})"
        else:
            st = adb_device_state(adb, serial)
            if st == "device":
                return True, "device", out_c
            if st == "unauthorized" or "unauthorized" in low or "failed to authenticate" in low:
                return False, "unauthorized", out_c
            last_detail = f"rc={rc_c} state={st} ({out_c})"

        adb_evict(adb, serial)
        if attempt + 1 < attempts:
            time.sleep(0.5)
            if probe_tcp_adbd_locked(target.host, target.port):
                break

    if probe_tcp_adbd_locked(target.host, target.port):
        msg = (
            f"TCP {serial} is open but adbd is locked on a stale session (0-byte EOF) — "
            f"{target.recovery_hint}."
        )
        log.error("[%s] %s", target.name, msg)
        return False, "adbd_locked", msg

    log.error("[%s] ADB connect failed (%s)", target.name, last_detail or "offline")
    return False, "offline", last_detail or "offline"


def is_workout_active(url: str) -> tuple[bool, str]:
    try:
        with urllib.request.urlopen(url, timeout=3.0) as r:
            data = json.loads(r.read().decode("utf-8", errors="replace") or "{}")
        mode = str(data.get("mode") or "standby").strip().lower()
        return mode != "standby", mode
    except Exception as exc:
        return False, f"hub_unreachable({exc})"


def read_uptime_sec(adb: str, serial: str) -> float | None:
    rc, out = adb_sh(adb, serial, "cat /proc/uptime", timeout=6.0)
    if rc != 0 or not out:
        return None
    m = re.match(r"^\s*(\d+(?:\.\d+)?)", out)
    return float(m.group(1)) if m else None


def parse_mem_stats(adb: str, serial: str) -> dict[str, Any]:
    _, mem = adb_sh(adb, serial, "grep -E 'MemAvailable|SwapTotal|SwapFree' /proc/meminfo")
    _, up = adb_sh(adb, serial, "uptime")
    avail_kb = 0
    swap_tot = 0
    swap_free = 0
    m_av = re.search(r"MemAvailable:\s+(\d+)\s+kB", mem)
    if m_av:
        avail_kb = int(m_av.group(1))
    m_st = re.search(r"SwapTotal:\s+(\d+)\s+kB", mem)
    if m_st:
        swap_tot = int(m_st.group(1))
    m_sf = re.search(r"SwapFree:\s+(\d+)\s+kB", mem)
    if m_sf:
        swap_free = int(m_sf.group(1))
    swap_used_kb = max(0, swap_tot - swap_free)
    return {"memAvailMb": round(avail_kb / 1024.0, 1), "swapUsedMb": round(swap_used_kb / 1024.0, 1), "uptime": up}


def _ensure_connected(adb: str, target: TvTarget) -> bool:
    serial = f"{target.host}:{target.port}"
    if adb_device_state(adb, serial) == "device":
        return True
    if not tcp_open(target.host, target.port, 0.8):
        return False
    adb_disconnect(adb, serial)
    rc, out = adb_run(adb, ["connect", serial], timeout=6.0)
    return rc == 0 and ("connected" in out.lower()) and adb_device_state(adb, serial) == "device"


def sleep_tv(adb: str, target: TvTarget, log: logging.Logger) -> bool:
    serial = f"{target.host}:{target.port}"
    sent_sleep = False
    for attempt in range(3):
        if not _ensure_connected(adb, target):
            if sent_sleep and not tcp_open(target.host, target.port, 0.8):
                log.info("[%s] Back asleep cleanly (deep standby: %s closed after KEYCODE_SLEEP)", target.name, serial)
                return True
            log.warning("[%s] Sleep attempt %d: ADB not connected; retrying...", target.name, attempt + 1)
            time.sleep(2.0)
            continue

        rc_k, out_k = adb_sh(adb, serial, "input keyevent 223", timeout=8.0)
        if rc_k == 0:
            sent_sleep = True
        time.sleep(2.0)
        rc_p, pwr = adb_sh(adb, serial, "dumpsys power | grep -E 'mWakefulness=|Display Power'", timeout=8.0)
        if rc_p == 0 and "Display Power: state=OFF" in pwr and "mWakefulness=Asleep" in pwr:
            log.info("[%s] Back asleep cleanly (%s)", target.name, pwr.replace("\n", " | "))
            return True
        if sent_sleep and not tcp_open(target.host, target.port, 0.8):
            log.info("[%s] Back asleep cleanly (deep standby: %s closed after KEYCODE_SLEEP)", target.name, serial)
            return True
        log.warning(
            "[%s] Sleep attempt %d saw %s; retrying...",
            target.name,
            attempt + 1,
            (pwr or out_k or f"rc={rc_p}").replace("\n", " | "),
        )
    log.warning("[%s] Display did not confirm OFF after 3 attempts (TV idle timeout will sleep it).", target.name)
    return False


def reboot_one_tv(target: TvTarget, *, adb: str, dry_run: bool, force: bool, log: logging.Logger) -> int:
    serial = f"{target.host}:{target.port}"
    was_tcp_open = tcp_open(target.host, target.port, 0.9)
    wol_woken = False

    if not was_tcp_open:
        if dry_run:
            log.info("[%s] Deep standby (TCP %d closed) — [DRY-RUN] would WoL, reboot, and re-sleep.", target.name, target.port)
            return 0
        log.info("[%s] Deep standby (%s closed); sending WoL...", target.name, serial)
        for m in target.macs:
            send_wol(m)
        wol_woken = True
        for i in range(15):
            time.sleep(1.0)
            if tcp_open(target.host, target.port, 0.6):
                break
            if i in (4, 9):
                for m in target.macs:
                    send_wol(m)
        if not tcp_open(target.host, target.port, 1.0):
            log.warning("[%s] Unreachable after WoL; skipping nightly reboot.", target.name)
            return 0

    try:
        ok, st, _detail = connect_adb(adb, target, log=log)
        if not ok:
            return 1

        if not wol_woken:
            rc_p, pwr = adb_sh(adb, serial, "dumpsys power | grep -E 'mWakefulness=|Display Power'")
            if rc_p != 0:
                log.error("[%s] Failed to read display power state (%s)", target.name, pwr)
                return 1
            is_awake = ("mWakefulness=Awake" in pwr) and ("Display Power: state=ON" in pwr)
            if is_awake and not force:
                log.info("[%s] Skipping reboot: TV screen is actively ON (%s)", target.name, pwr.replace("\n", " | "))
                return 0

        pre_uptime_sec = read_uptime_sec(adb, serial)
        before = parse_mem_stats(adb, serial)
        log.info(
            "[%s] Pre-reboot: MemAvailable=%.1f MB, swapUsed=%.1f MB (%s)",
            target.name,
            before["memAvailMb"],
            before["swapUsedMb"],
            before["uptime"],
        )
        if dry_run:
            log.info(
                "[%s] [DRY-RUN] Guards passed; would reboot%s and sleep.",
                target.name,
                f", launch {target.launch_activity}," if target.launch_activity else "",
            )
            return 0

        t0 = time.perf_counter()
        adb_run(adb, ["-s", serial, "reboot"], timeout=6.0)
        adb_disconnect(adb, serial)

        # Confirm the TV actually begins shutting down (prevents stale pre-reboot boot_completed=1 false positives).
        saw_down = False
        for wait_step in range(10):
            time.sleep(2.0)
            if not tcp_open(target.host, target.port, 0.5):
                saw_down = True
                break
            if wait_step == 6:
                # Still reachable 14s after `adb reboot`: check if it already rebooted fast or ignored the command.
                if _ensure_connected(adb, target):
                    cur_up = read_uptime_sec(adb, serial)
                    if pre_uptime_sec is not None and cur_up is not None and cur_up < pre_uptime_sec:
                        saw_down = True
                        break
                    log.warning("[%s] Still up %.0fs after adb reboot; retrying reboot via svc power reboot...", target.name, time.perf_counter() - t0)
                    adb_sh(adb, serial, "svc power reboot", timeout=5.0)
                    adb_disconnect(adb, serial)

        booted = False
        for i in range(45):
            try:
                adb_disconnect(adb, serial)
                if not tcp_open(target.host, target.port, 0.6):
                    saw_down = True
                    if i in (8, 16, 24):
                        for m in target.macs:
                            send_wol(m)
                    time.sleep(3.0)
                    continue
                rc_c, out_c = adb_run(adb, ["connect", serial], timeout=6.0)
                if rc_c == 0 and "connected" in out_c.lower():
                    rc_b, bc = adb_sh(adb, serial, "getprop sys.boot_completed", timeout=5.0)
                    if rc_b == 0 and bc.strip() == "1":
                        post_up = read_uptime_sec(adb, serial)
                        uptime_reset = (
                            pre_uptime_sec is not None
                            and post_up is not None
                            and post_up < pre_uptime_sec
                            and post_up < 180.0
                        )
                        if saw_down or uptime_reset:
                            booted = True
                            log.info(
                                "[%s] Boot completed in %.1fs (uptime=%.0fs)",
                                target.name,
                                time.perf_counter() - t0,
                                post_up if post_up is not None else -1.0,
                            )
                            break
                        log.warning(
                            "[%s] Ignoring stale sys.boot_completed=1 (uptime=%.0fs vs pre=%.0fs); waiting for reboot...",
                            target.name,
                            post_up if post_up is not None else -1.0,
                            pre_uptime_sec if pre_uptime_sec is not None else -1.0,
                        )
            except Exception:
                pass
            time.sleep(3.0)

        if not booted:
            log.error("[%s] Did not return from reboot on ADB within 150s", target.name)
            return 1

        time.sleep(target.settle_sec)
        _ensure_connected(adb, target)
        if target.launch_activity:
            adb_sh(adb, serial, f"am start -n {target.launch_activity}", timeout=10.0)
            time.sleep(10.0)

        _ensure_connected(adb, target)
        after = parse_mem_stats(adb, serial)
        log.info("[%s] Post-reboot: MemAvailable=%.1f MB, swapUsed=%.1f MB", target.name, after["memAvailMb"], after["swapUsedMb"])
        sleep_tv(adb, target, log)
        return 0
    finally:
        # CRITICAL: Never leave an idle ADB TCP socket open when Fire OS sleeps (wedges adbd).
        adb_disconnect(adb, serial)


def main() -> None:
    ap = argparse.ArgumentParser(description="Workout-guarded 4 AM nightly reboot for Gym Fire TVs (.204 & .230).")
    ap.add_argument("--only", choices=("all", "wallboard", "hisense"), default="all")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    log = configure_log()

    active, mode = is_workout_active(DEFAULT_HUB_STATE_URL)
    if active and not args.force:
        log.info("Skipping nightly TV reboots: workout active (mode=%s)", mode)
        sys.exit(0)

    adb = find_adb()
    if args.only == "wallboard":
        targets = (DEFAULT_TARGETS[0],)
    elif args.only == "hisense":
        targets = (DEFAULT_TARGETS[1],)
    else:
        targets = DEFAULT_TARGETS

    worst_rc = 0
    for tgt in targets:
        try:
            rc = reboot_one_tv(tgt, adb=adb, dry_run=args.dry_run, force=args.force, log=log)
            if rc != 0:
                worst_rc = rc
        except Exception as exc:
            log.exception("[%s] Unexpected error during nightly reboot: %s", tgt.name, exc)
            worst_rc = 1
    sys.exit(worst_rc)


if __name__ == "__main__":
    main()
