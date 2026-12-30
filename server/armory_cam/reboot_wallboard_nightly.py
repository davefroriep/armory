"""Scheduled nightly reboot + clean re-sleep for Gym Fire TVs (Toshiba Wallboard .204 & Hisense 43" .230).

Runs at 04:00 AM daily via Windows Scheduled Task `ArmoryWallboard_NightlyReboot`
(`StartWhenAvailable=False` so it never triggers mid-day after an OptiPlex reboot).
Clears Fire OS launcher RAM creep and compressed `zram0` swap buildup while guaranteeing:
  - Skips cleanly if an Armory Fit workout is active (`mode != "standby"`).
  - Skips any TV whose screen is already actively ON (`Awake` + `state=ON`) before WoL.
  - Pre-launches `com.froriep.armorywallboard/.WallboardActivity` on Toshiba `.204` after boot.
  - Leaves Hisense `.230` clean on Home and verifies `KEYCODE_SLEEP` (`223`) -> `Display Power: state=OFF` on both.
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


@dataclass(frozen=True)
class TvTarget:
    name: str
    host: str
    port: int
    macs: tuple[str, ...]
    launch_activity: str = ""
    settle_sec: float = 18.0


DEFAULT_TARGETS: tuple[TvTarget, ...] = (
    TvTarget(
        name="Toshiba Wallboard",
        host="192.168.1.204",
        port=5555,
        macs=("08:97:98:1f:4c:2b", "08:97:98:22:59:6b"),
        launch_activity=WALLBOARD_ACTIVITY,
        settle_sec=18.0,
    ),
    TvTarget(
        name="Hisense 43\" Main TV",
        host="192.168.1.230",
        port=5555,
        macs=("bc:09:b9:e7:35:26",),
        launch_activity="",
        settle_sec=22.0,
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


def adb_sh(adb: str, serial: str, cmd: str, timeout: float = 12.0) -> tuple[int, str]:
    try:
        r = subprocess.run([adb, "-s", serial, "shell", cmd], capture_output=True, text=True, timeout=timeout)
        return int(r.returncode), (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, "timeout"


def is_workout_active(url: str) -> tuple[bool, str]:
    try:
        with urllib.request.urlopen(url, timeout=3.0) as r:
            data = json.loads(r.read().decode("utf-8", errors="replace") or "{}")
        mode = str(data.get("mode") or "standby").strip().lower()
        return mode != "standby", mode
    except Exception as exc:
        return False, f"hub_unreachable({exc})"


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


def sleep_tv(adb: str, serial: str, name: str, log: logging.Logger) -> None:
    for attempt in range(3):
        adb_sh(adb, serial, "input keyevent 223", timeout=8)
        time.sleep(2.0)
        _, pwr = adb_sh(adb, serial, "dumpsys power | grep -E 'mWakefulness=|Display Power'", timeout=8)
        if "Display Power: state=OFF" in pwr and "mWakefulness=Asleep" in pwr:
            log.info("[%s] Back asleep cleanly (%s)", name, pwr.replace("\n", " | "))
            return
        log.warning("[%s] Sleep attempt %d saw %s; retrying...", name, attempt + 1, pwr.replace("\n", " | "))
    log.warning("[%s] Display did not confirm OFF after 3 attempts (TV idle timeout will sleep it).", name)


def reboot_one_tv(target: TvTarget, *, adb: str, dry_run: bool, force: bool, log: logging.Logger) -> int:
    serial = f"{target.host}:{target.port}"
    was_tcp_open = tcp_open(target.host, target.port, 0.9)
    wol_woken = False

    if not was_tcp_open:
        if dry_run:
            log.info("[%s] Deep standby (TCP 5555 closed) — [DRY-RUN] would WoL, reboot, and re-sleep.", target.name)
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

    subprocess.run([adb, "connect", serial], capture_output=True, text=True, timeout=8)
    if not wol_woken:
        _, pwr = adb_sh(adb, serial, "dumpsys power | grep -E 'mWakefulness=|Display Power'")
        is_awake = ("mWakefulness=Awake" in pwr) and ("Display Power: state=ON" in pwr)
        if is_awake and not force:
            log.info("[%s] Skipping reboot: TV screen is actively ON (%s)", target.name, pwr.replace("\n", " | "))
            return 0

    before = parse_mem_stats(adb, serial)
    log.info("[%s] Pre-reboot: MemAvailable=%.1f MB, swapUsed=%.1f MB (%s)", target.name, before["memAvailMb"], before["swapUsedMb"], before["uptime"])
    if dry_run:
        log.info("[%s] [DRY-RUN] Guards passed; would reboot%s and sleep.", target.name, f", launch {target.launch_activity}," if target.launch_activity else "")
        return 0

    t0 = time.perf_counter()
    try:
        subprocess.run([adb, "-s", serial, "reboot"], capture_output=True, text=True, timeout=6)
    except subprocess.TimeoutExpired:
        pass
    time.sleep(14.0)

    booted = False
    for i in range(45):
        try:
            subprocess.run([adb, "disconnect", serial], capture_output=True, text=True, timeout=4)
            if not tcp_open(target.host, target.port, 0.6):
                if i in (8, 16, 24):
                    for m in target.macs:
                        send_wol(m)
                time.sleep(3.0)
                continue
            c = subprocess.run([adb, "connect", serial], capture_output=True, text=True, timeout=5)
            if "connected" in (c.stdout + c.stderr).lower():
                rc, bc = adb_sh(adb, serial, "getprop sys.boot_completed", timeout=5)
                if rc == 0 and bc.strip() == "1":
                    booted = True
                    log.info("[%s] Boot completed in %.1fs", target.name, time.perf_counter() - t0)
                    break
        except Exception:
            pass
        time.sleep(3.0)

    if not booted:
        log.error("[%s] Did not return on ADB within 150s after reboot", target.name)
        return 1

    time.sleep(target.settle_sec)
    if target.launch_activity:
        adb_sh(adb, serial, f"am start -n {target.launch_activity}", timeout=10)
        time.sleep(10.0)

    after = parse_mem_stats(adb, serial)
    log.info("[%s] Post-reboot: MemAvailable=%.1f MB, swapUsed=%.1f MB", target.name, after["memAvailMb"], after["swapUsedMb"])
    sleep_tv(adb, serial, target.name, log)
    return 0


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
