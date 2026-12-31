"""Unit tests for reboot_wallboard_nightly.py (disconnect guarantees, locked-adbd handling, reboot verification)."""

from __future__ import annotations

import logging
from pathlib import Path
import sys
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import reboot_wallboard_nightly as mod  # noqa: E402


def _make_logger(name: str) -> tuple[logging.Logger, list[str]]:
    records: list[str] = []

    class _ListHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(f"{record.levelname}: {record.getMessage()}")

    log = logging.getLogger(name)
    log.handlers.clear()
    log.setLevel(logging.INFO)
    log.propagate = False
    log.addHandler(_ListHandler())
    return log, records


class RebootWallboardNightlyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.toshiba = mod.DEFAULT_TARGETS[0]
        self.hisense = mod.DEFAULT_TARGETS[1]

    def test_always_disconnects_after_clean_reboot(self) -> None:
        log, records = _make_logger("test_clean_reboot")
        serial = f"{self.toshiba.host}:{self.toshiba.port}"
        adb_calls: list[list[str]] = []
        tcp_seq = iter([True, False, True, True, True])
        uptime_seq = iter([28000.0, 35.0])

        def fake_adb_run(adb: str, args: list[str], *, timeout: float = 10.0) -> tuple[int, str]:
            adb_calls.append(list(args))
            if args == ["connect", serial]:
                return 0, f"connected to {serial}"
            if args == ["devices"]:
                return 0, f"List of devices attached\n{serial}\tdevice\n"
            if args[:2] == ["disconnect", serial]:
                return 0, f"disconnected {serial}"
            if args[:3] == ["-s", serial, "reboot"]:
                return 0, ""
            if args[:3] == ["-s", serial, "shell"]:
                cmd = args[3]
                if "dumpsys power" in cmd:
                    return 0, "mWakefulness=Asleep\nDisplay Power: state=OFF"
                if "cat /proc/uptime" in cmd:
                    return 0, f"{next(uptime_seq)} 10.0"
                if "/proc/meminfo" in cmd:
                    return 0, "MemAvailable: 260000 kB\nSwapTotal: 524288 kB\nSwapFree: 480000 kB"
                if cmd == "uptime":
                    return 0, "04:00:03 up 7:46"
                if "sys.boot_completed" in cmd:
                    return 0, "1"
                if "am start" in cmd or "input keyevent 223" in cmd:
                    return 0, ""
            return 0, ""

        with (
            mock.patch.object(mod, "tcp_open", side_effect=lambda *a, **kw: next(tcp_seq, True)),
            mock.patch.object(mod, "adb_run", side_effect=fake_adb_run),
            mock.patch.object(mod.time, "sleep", return_value=None),
        ):
            rc = mod.reboot_one_tv(self.toshiba, adb="adb.exe", dry_run=False, force=False, log=log)

        self.assertEqual(rc, 0)
        self.assertEqual(adb_calls[-1], ["disconnect", serial], "must always disconnect in finally:")
        self.assertTrue(any("Back asleep cleanly" in r for r in records))
        self.assertTrue(any("am start -n com.froriep.armorywallboard/.WallboardActivity" in " ".join(c) for c in adb_calls))

    def test_always_disconnects_when_skipped_awake_or_dry_run(self) -> None:
        serial = f"{self.toshiba.host}:{self.toshiba.port}"
        for dry_run, pwr_out in [
            (False, "mWakefulness=Awake\nDisplay Power: state=ON"),
            (True, "mWakefulness=Asleep\nDisplay Power: state=OFF"),
        ]:
            log, _ = _make_logger(f"test_disc_{dry_run}")
            adb_calls: list[list[str]] = []

            def fake_adb_run(adb: str, args: list[str], *, timeout: float = 10.0) -> tuple[int, str]:
                adb_calls.append(list(args))
                if args == ["connect", serial]:
                    return 0, f"connected to {serial}"
                if args == ["devices"]:
                    return 0, f"List of devices attached\n{serial}\tdevice\n"
                if args[:3] == ["-s", serial, "shell"]:
                    cmd = args[3]
                    if "dumpsys power" in cmd:
                        return 0, pwr_out
                    if "cat /proc/uptime" in cmd:
                        return 0, "12000.0 10.0"
                    if "/proc/meminfo" in cmd:
                        return 0, "MemAvailable: 240000 kB\nSwapTotal: 524288 kB\nSwapFree: 440000 kB"
                    return 0, "04:00:00 up 3:20"
                return 0, ""

            with (
                mock.patch.object(mod, "tcp_open", return_value=True),
                mock.patch.object(mod, "adb_run", side_effect=fake_adb_run),
                mock.patch.object(mod.time, "sleep", return_value=None),
            ):
                rc = mod.reboot_one_tv(self.toshiba, adb="adb.exe", dry_run=dry_run, force=False, log=log)

            self.assertEqual(rc, 0)
            self.assertEqual(adb_calls[-1], ["disconnect", serial])

    def test_connect_timeout_and_locked_adbd_reports_power_cycle_not_remote(self) -> None:
        log, records = _make_logger("test_locked_adbd")
        serial = f"{self.toshiba.host}:{self.toshiba.port}"
        adb_calls: list[list[str]] = []

        def fake_adb_run(adb: str, args: list[str], *, timeout: float = 10.0) -> tuple[int, str]:
            adb_calls.append(list(args))
            if args == ["connect", serial]:
                return 124, "timeout after 10s"
            if args == ["devices"]:
                return 0, f"List of devices attached\n{serial}\toffline\n"
            return 0, ""

        with (
            mock.patch.object(mod, "tcp_open", return_value=True),
            mock.patch.object(mod, "probe_tcp_adbd_locked", return_value=True),
            mock.patch.object(mod, "adb_run", side_effect=fake_adb_run),
            mock.patch.object(mod.time, "sleep", return_value=None),
        ):
            rc = mod.reboot_one_tv(self.toshiba, adb="adb.exe", dry_run=False, force=False, log=log)

        self.assertEqual(rc, 1)
        self.assertEqual(adb_calls[-1], ["disconnect", serial])
        # Should fail fast after attempt 1 detects EOF-locked adbd (only 1 connect attempt, not 2)
        connect_attempts = [c for c in adb_calls if c == ["connect", serial]]
        self.assertEqual(len(connect_attempts), 1)
        joined = "\n".join(records)
        self.assertIn("adbd is locked on a stale session", joined)
        self.assertIn("power button or unplug/replug", joined)
        self.assertNotIn("toggle ADB", joined)
        self.assertNotIn("Developer Options", joined)

    def test_rejects_stale_pre_reboot_boot_completed_and_handles_deep_standby_sleep(self) -> None:
        log, records = _make_logger("test_hisense_stale_boot")
        serial = f"{self.hisense.host}:{self.hisense.port}"
        adb_calls: list[list[str]] = []
        # Step sequence:
        # 1. initial tcp_open -> True
        # 2. shutdown watch (10 polls): stays True until wait_step=6 triggers svc power reboot, then drops on wait_step=7!
        # 3. post-reboot poll: False once, then True -> boot_completed=1 + reset uptime=28.0
        # 4. sleep_tv: sends KEYCODE_SLEEP (rc=0), then TV enters deep standby (tcp_open -> False)
        shutdown_polls = [True] * 7 + [False]
        tcp_events = iter([True, *shutdown_polls, False, True, True, True, False, False])
        # Pre-reboot uptime=29000, wait_step=6 check=29014 (not reset yet), post-reboot=28
        uptime_vals = iter([29000.0, 29014.0, 28.0])
        sleep_sent = {"done": False}

        def fake_adb_run(adb: str, args: list[str], *, timeout: float = 10.0) -> tuple[int, str]:
            adb_calls.append(list(args))
            if args == ["connect", serial]:
                return 0, f"connected to {serial}"
            if args == ["devices"]:
                if sleep_sent["done"]:
                    return 0, "List of devices attached\n"
                return 0, f"List of devices attached\n{serial}\tdevice\n"
            if args[:3] == ["-s", serial, "shell"]:
                cmd = args[3]
                if "dumpsys power" in cmd:
                    if sleep_sent["done"]:
                        return 1, f"adb.exe: device '{serial}' not found"
                    return 0, "mWakefulness=Asleep\nDisplay Power: state=OFF"
                if "cat /proc/uptime" in cmd:
                    return 0, f"{next(uptime_vals)} 5.0"
                if "/proc/meminfo" in cmd:
                    return 0, "MemAvailable: 600000 kB\nSwapTotal: 524288 kB\nSwapFree: 520000 kB"
                if cmd == "uptime":
                    return 0, "04:00:15 up 8:03"
                if "svc power reboot" in cmd:
                    return 0, ""
                if "sys.boot_completed" in cmd:
                    return 0, "1"
                if "input keyevent 223" in cmd:
                    sleep_sent["done"] = True
                    return 0, ""
            return 0, ""

        with (
            mock.patch.object(mod, "tcp_open", side_effect=lambda *a, **kw: next(tcp_events, False)),
            mock.patch.object(mod, "adb_run", side_effect=fake_adb_run),
            mock.patch.object(mod.time, "sleep", return_value=None),
        ):
            rc = mod.reboot_one_tv(self.hisense, adb="adb.exe", dry_run=False, force=False, log=log)

        self.assertEqual(rc, 0)
        self.assertEqual(adb_calls[-1], ["disconnect", serial])
        joined = "\n".join(records)
        self.assertIn("retrying reboot via svc power reboot", joined)
        self.assertIn("Boot completed", joined)
        self.assertIn("deep standby", joined)


if __name__ == "__main__":
    unittest.main()
