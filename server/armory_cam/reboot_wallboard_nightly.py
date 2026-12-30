"""Scheduled nightly reboot + Wallboard pre-warm + re-sleep for Toshiba Wallboard (.204).

Designed to run at 04:00 AM daily via Windows Scheduled Task `ArmoryWallboard_NightlyReboot`
(`StartWhenAvailable=False` so it never runs mid-day after an OptiPlex reboot).
Clears Fire OS 6 launcher RAM creep and `zram0` swap buildup while guaranteeing:
  - Skips cleanly if an Armory Fit workout is active (`mode != "standby"`).
  - Skips cleanly if the Wallboard TV screen is already awake (`Awake` + `state=ON`).
  - Re-launches `com.froriep.armorywallboard/.WallboardActivity` after boot so WebView is warm.
  - Sends `KEYCODE_SLEEP` (`223`) and verifies the panel is back asleep (`Display Power: state=OFF`).
"""

from __future__ import annotations

import argparse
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

DEFAULT_HOST = "192.168.1.204"
DEFAULT_PORT = 5555
DEFAULT_MACS = ("08:97:98:1f:4c:2b", "08:97:98:22:59:6b")
DEFAULT_HUB_STATE_URL = "http://127.0.0.1:8766/wallboard/state"
WALLBOARD_ACTIVITY = "com.froriep.armorywallboard/.WallboardActivity"
LOG_PATH = Path(r"S:\ArmoryCam\logs\wallboard_nightly_reboot.log")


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
    _, swaps = adb_sh(adb, serial, "cat /proc/swaps")
    _, up = adb_sh(adb, serial, "uptime")
    avail_kb = 0
    zram_used_kb = 0
    m_av = re.search(r"MemAvailable:\s+(\d+)\s+kB", mem)
    if m_av:
        avail_kb = int(m_av.group(1))
    m_zr = re.search(r"zram0\s+\S+\s+\d+\s+(\d+)", swaps)
    if m_zr:
        zram_used_kb = int(m_zr.group(1))
    return {"memAvailMb": round(avail_kb / 1024.0, 1), "zramUsedMb": round(zram_used_kb / 1024.0, 1), "uptime": up}


def run_reboot(*, host: str, port: int, dry_run: bool, force: bool, log: logging.Logger) -> int:
    adb = find_adb()
    serial = f"{host}:{port}"

    active, mode = is_workout_active(DEFAULT_HUB_STATE_URL)
    if active and not force:
        log.info("Skipping Wallboard reboot: workout active (mode=%s)", mode)
        return 0

    if not tcp_open(host, port, 1.0):
        log.info("Wallboard %s not immediately reachable; sending WoL...", serial)
        for m in DEFAULT_MACS:
            send_wol(m)
        for _ in range(12):
            time.sleep(1.0)
            if tcp_open(host, port, 0.8):
                break
        if not tcp_open(host, port, 1.0):
            log.warning("Wallboard %s unreachable after WoL; skipping nightly reboot.", serial)
            return 0

    subprocess.run([adb, "connect", serial], capture_output=True, text=True, timeout=8)
    _, pwr = adb_sh(adb, serial, "dumpsys power | grep -E 'mWakefulness=|Display Power'")
    is_awake = ("mWakefulness=Awake" in pwr) and ("Display Power: state=ON" in pwr)
    if is_awake and not force:
        log.info("Skipping Wallboard reboot: TV screen is currently awake (%s)", pwr.replace("\n", " | "))
        return 0

    before = parse_mem_stats(adb, serial)
    log.info("Pre-reboot %s: MemAvailable=%.1f MB, zram0=%.1f MB (%s)", serial, before["memAvailMb"], before["zramUsedMb"], before["uptime"])
    if dry_run:
        log.info("[DRY-RUN] Guards passed; would reboot, launch Wallboard, and sleep %s.", serial)
        return 0

    # Issue reboot (ADB over TCP commonly hangs as Wi-Fi drops, so bound timeout cleanly)
    t0 = time.perf_counter()
    try:
        subprocess.run([adb, "-s", serial, "reboot"], capture_output=True, text=True, timeout=6)
    except subprocess.TimeoutExpired:
        pass
    time.sleep(12.0)

    booted = False
    for _ in range(45):
        try:
            subprocess.run([adb, "disconnect", serial], capture_output=True, text=True, timeout=4)
            c = subprocess.run([adb, "connect", serial], capture_output=True, text=True, timeout=5)
            if "connected" in (c.stdout + c.stderr).lower():
                rc, bc = adb_sh(adb, serial, "getprop sys.boot_completed", timeout=5)
                if rc == 0 and bc.strip() == "1":
                    booted = True
                    log.info("Boot completed in %.1fs", time.perf_counter() - t0)
                    break
        except Exception:
            pass
        time.sleep(3.0)

    if not booted:
        log.error("Wallboard %s did not return on ADB within 150s after reboot", serial)
        return 1

    # Let Fire OS settle, pre-warm Armory Wallboard APK, then cleanly sleep display
    time.sleep(18.0)
    adb_sh(adb, serial, f"am start -n {WALLBOARD_ACTIVITY}", timeout=10)
    time.sleep(10.0)
    after = parse_mem_stats(adb, serial)
    log.info("Post-reboot %s: MemAvailable=%.1f MB, zram0=%.1f MB", serial, after["memAvailMb"], after["zramUsedMb"])

    for attempt in range(2):
        adb_sh(adb, serial, "input keyevent 223", timeout=8)
        time.sleep(2.0)
        _, pwr_after = adb_sh(adb, serial, "dumpsys power | grep -E 'mWakefulness=|Display Power'", timeout=8)
        if "Display Power: state=OFF" in pwr_after or "mWakefulness=Asleep" in pwr_after:
            log.info("Wallboard back asleep cleanly (%s)", pwr_after.replace("\n", " | "))
            return 0
        log.warning("Sleep attempt %d saw %s; retrying...", attempt + 1, pwr_after.replace("\n", " | "))

    log.warning("Wallboard rebooted cleanly, but display did not confirm OFF (Fire TV idle timeout will sleep it).")
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description="Workout-guarded nightly reboot for Toshiba Wallboard (.204).")
    ap.add_argument("--host", default=DEFAULT_HOST)
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    log = configure_log()
    sys.exit(run_reboot(host=args.host, port=args.port, dry_run=args.dry_run, force=args.force, log=log))


if __name__ == "__main__":
    main()
