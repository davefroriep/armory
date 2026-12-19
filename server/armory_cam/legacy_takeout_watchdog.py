"""Self-disarming Google Takeout ZIP watchdog for the Legacy Lift Video Archive.

Designed to run every 5 minutes via Windows Scheduled Task
``ArmoryLegacyTakeoutWatchdog`` (``pythonw.exe``). Uses zero AI tokens while waiting:
  1. Checks ``My Drive/Takeout/`` via ``DriveAuthClient.list_takeout_zips()``.
  2. Applies a 2-tick settle guard (count + IDs + names + byte sizes + modifiedTime
     must remain unchanged across 2 consecutive ticks so Google finishes writing
     all split ``-001.zip`` / ``-002.zip`` parts before extraction begins).
  3. Streams ONLY videos + sidecar JSONs to ``S:\\ArmoryCam\\legacy\\raw\\takeout\\``
     (never deletes Drive ZIPs automatically), runs ``--prep-local`` and
     ``Stage 1b -> Stage 2 -> Stage 3`` (``--workers 2``).
  4. Sends an ``ntfy`` alert linking to ``http://192.168.1.152:8766/legacy-audit``
     and self-disarms via ``Disable-ScheduledTask`` once complete (or paused on
     spend cap / 2 consecutive run errors so it never spams alerts).

Usage:
    python server/armory_cam/legacy_takeout_watchdog.py
    python server/armory_cam/legacy_takeout_watchdog.py --force-run --no-disarm
"""

from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import json
import os
import subprocess
import sys
import traceback
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import legacy_pipeline as lp  # noqa: E402
import legacy_takeout_pull as ltp  # noqa: E402

DEFAULT_TASK_NAME = "ArmoryLegacyTakeoutWatchdog"
DEFAULT_REVIEW_URL = "http://192.168.1.152:8766/legacy-audit"
NTFY_SCRIPT = Path(r"C:\Users\davef\.gemini\config\skills\ntfy-alerts\scripts\send_ntfy.py")


def _utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _log(root: Path, msg: str) -> None:
    line = f"[{_utc_now()}] {msg}"
    try:
        root.mkdir(parents=True, exist_ok=True)
        with (root / "watchdog.log").open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    try:
        if sys.stdout is not None:
            print(line, flush=True)
    except Exception:
        pass


def _state_path(root: Path) -> Path:
    return root / "watchdog_state.json"


def _lock_path(root: Path) -> Path:
    return root / ".watchdog.lock"


def load_watchdog_state(root: Path) -> dict[str, Any]:
    sp = _state_path(root)
    if sp.exists():
        try:
            data = json.loads(sp.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {
        "status": "waiting",
        "stable_ticks": 0,
        "seen_signature": [],
        "consecutive_errors": 0,
        "last_check": None,
        "last_run": None,
    }


def save_watchdog_state(state: dict[str, Any], root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    sp = _state_path(root)
    tmp = sp.with_name(f".watchdog_state.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(tmp, sp)


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong(0)
            ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
            return bool(ok) and exit_code.value == 259  # STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def acquire_lock(root: Path) -> bool:
    """Acquire PID-checked lock file; recovers cleanly if a prior PID died."""
    root.mkdir(parents=True, exist_ok=True)
    lp_file = _lock_path(root)
    if lp_file.exists():
        try:
            info = json.loads(lp_file.read_text(encoding="utf-8"))
            old_pid = int(info.get("pid") or 0)
            if old_pid and old_pid != os.getpid() and _pid_alive(old_pid):
                return False
        except Exception:
            pass
        try:
            lp_file.unlink(missing_ok=True)
        except Exception:
            return False
    try:
        fd = os.open(str(lp_file), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "at": _utc_now()}, f)
        return True
    except FileExistsError:
        return False


def release_lock(root: Path) -> None:
    lp_file = _lock_path(root)
    try:
        if lp_file.exists():
            info = json.loads(lp_file.read_text(encoding="utf-8"))
            if int(info.get("pid") or 0) == os.getpid():
                lp_file.unlink(missing_ok=True)
    except Exception:
        try:
            lp_file.unlink(missing_ok=True)
        except Exception:
            pass


def build_takeout_signature(zips: list[dict[str, Any]]) -> list[list[Any]]:
    return [
        [
            str(z.get("id") or ""),
            str(z.get("name") or ""),
            int(z.get("size") or 0),
            str(z.get("modifiedTime") or ""),
        ]
        for z in sorted(zips, key=lambda x: str(x.get("name") or ""))
    ]


def evaluate_takeout_stability(
    zips: list[dict[str, Any]],
    prev_state: dict[str, Any],
    settle_ticks: int = 2,
) -> tuple[str, dict[str, Any]]:
    """Pure state-machine checking whether Takeout ZIPs are stable for pull.

    Returns ``(action, next_state)`` where action is ``'waiting'``, ``'settling'``,
    or ``'ready'``.
    """
    nxt = dict(prev_state)
    nxt["last_check"] = _utc_now()
    if not zips:
        nxt["status"] = "waiting"
        nxt["stable_ticks"] = 0
        nxt["seen_signature"] = []
        return "waiting", nxt

    sig = build_takeout_signature(zips)
    prev_sig = prev_state.get("seen_signature") or []
    if sig != prev_sig:
        nxt["status"] = "settling"
        nxt["stable_ticks"] = 1
        nxt["seen_signature"] = sig
        return "settling", nxt

    ticks = int(prev_state.get("stable_ticks") or 0) + 1
    nxt["stable_ticks"] = ticks
    nxt["seen_signature"] = sig
    if ticks >= settle_ticks:
        nxt["status"] = "ready"
        return "ready", nxt
    nxt["status"] = "settling"
    return "settling", nxt


def send_ntfy(
    title: str,
    message: str,
    *,
    priority: str = "high",
    tags: str = "weight_lifting,white_check_mark",
    url: str = DEFAULT_REVIEW_URL,
) -> bool:
    if not NTFY_SCRIPT.exists():
        return False
    cmd = [
        sys.executable,
        str(NTFY_SCRIPT),
        "--title", title,
        "--message", message,
        "--priority", priority,
        "--tags", tags,
        "--url", url,
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
        return res.returncode == 0
    except Exception:
        return False


def disarm_scheduled_task(task_name: str = DEFAULT_TASK_NAME) -> bool:
    if os.name != "nt":
        return False
    cmd = [
        "pwsh", "-NoProfile", "-Command",
        f"Disable-ScheduledTask -TaskName '{task_name}' -Confirm:$false | Out-Null",
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=20, check=False)
        return res.returncode == 0
    except Exception:
        return False


def run_watchdog_tick(
    *,
    root: Path = ltp.DEFAULT_LEGACY_ROOT,
    task_name: str = DEFAULT_TASK_NAME,
    no_disarm: bool = False,
    no_notify: bool = False,
    force_run: bool = False,
) -> dict[str, Any]:
    if not acquire_lock(root):
        _log(root, "Another watchdog instance is already running; skipping tick.")
        return {"action": "locked_skip"}

    try:
        state = load_watchdog_state(root)
        drive = ltp.DriveAuthClient()
        zips = drive.list_takeout_zips()
        action, next_state = evaluate_takeout_stability(zips, state)
        save_watchdog_state(next_state, root)

        if not force_run and action == "waiting":
            _log(root, "Takeout check: 0 ZIPs in My Drive/Takeout/ (waiting).")
            return {"action": "waiting", "zips": 0}

        if not force_run and action == "settling":
            total_gb = sum(int(z.get("size") or 0) for z in zips) / 1e9
            _log(root, f"Takeout check: {len(zips)} ZIP(s) ({total_gb:.2f} GB) seen, tick {next_state['stable_ticks']}/2 (settling).")
            return {"action": "settling", "zips": len(zips), "stable_ticks": next_state["stable_ticks"]}

        # Ready -> Pull -> Prep Local -> Stage 1b/2/3 -> Notify -> Disarm
        _log(root, f"Takeout READY ({len(zips)} ZIP(s)); starting video-only Range pull + pipeline.")
        next_state["status"] = "running"
        next_state["last_run"] = _utc_now()
        save_watchdog_state(next_state, root)

        pull_res = ltp.pull_takeout_zips(
            root=root,
            trash_zips=False,
            progress_cb=lambda m: _log(root, m),
        )
        prep_res = lp.prep_local_assets(root=root, progress_cb=lambda m: _log(root, m))
        batch_res = lp.run_batch(
            root=root,
            do_stage1b=True,
            do_stage2=True,
            do_stage3=True,
            workers=2,
            progress_cb=lambda m: _log(root, m),
        )

        added = int(pull_res.get("added") or 0)
        lifts = int(batch_res.get("lifts_found") or 0)
        non_lifts = int(batch_res.get("non_lifts") or 0)
        toks = batch_res.get("tokens") or {}
        tok_total = int(toks.get("total") or 0)

        next_state["last_pull"] = pull_res
        next_state["last_prep"] = prep_res
        next_state["last_batch"] = batch_res

        if batch_res.get("status") == "SPEND_CAP_HIT":
            next_state["status"] = "paused_spend_cap"
            save_watchdog_state(next_state, root)
            msg = f"Pulled {added} video(s), paused on Gemini spend cap. Raise cap at aistudio.google.com/spend, then re-run."
            _log(root, msg)
            if not no_notify:
                send_ntfy("Legacy Takeout Paused (Spend Cap)", msg, priority="high", tags="warning")
            if not no_disarm:
                disarm_scheduled_task(task_name)
            return {"action": "paused_spend_cap", "pull": pull_res, "batch": batch_res}

        next_state["status"] = "completed_disarmed" if not no_disarm else "completed"
        next_state["consecutive_errors"] = 0
        save_watchdog_state(next_state, root)

        msg = f"Pulled {added} new video(s). Total lifts found: {lifts}, non-lifts: {non_lifts}. Tokens: {tok_total:,}."
        _log(root, "COMPLETE: " + msg)
        if not no_notify:
            send_ntfy("Legacy Takeout Ready for Review", msg, priority="high", tags="weight_lifting,white_check_mark")
        if not no_disarm:
            ok = disarm_scheduled_task(task_name)
            _log(root, f"Self-disarm {task_name}: ok={ok}")
        return {"action": "completed", "pull": pull_res, "prep": prep_res, "batch": batch_res}

    except Exception as exc:
        state = load_watchdog_state(root)
        errs = int(state.get("consecutive_errors") or 0) + 1
        state["consecutive_errors"] = errs
        state["status"] = "error"
        state["last_error"] = str(exc)[:300]
        save_watchdog_state(state, root)
        _log(root, f"ERROR ({errs}): {exc}\n{traceback.format_exc()[-1200:]}")
        if not no_notify:
            send_ntfy("Legacy Takeout Watchdog Error", str(exc)[:180], priority="high", tags="warning")
        if errs >= 2 and not no_disarm:
            disarm_scheduled_task(task_name)
            _log(root, f"Disarmed {task_name} after {errs} consecutive errors.")
        return {"action": "error", "error": str(exc), "consecutive_errors": errs}
    finally:
        release_lock(root)


def main() -> int:
    ap = argparse.ArgumentParser(description="Self-disarming Google Takeout ZIP Watchdog")
    ap.add_argument("--root", type=Path, default=ltp.DEFAULT_LEGACY_ROOT)
    ap.add_argument("--task-name", default=DEFAULT_TASK_NAME)
    ap.add_argument("--no-disarm", action="store_true")
    ap.add_argument("--no-notify", action="store_true")
    ap.add_argument("--force-run", action="store_true")
    args = ap.parse_args()

    res = run_watchdog_tick(
        root=args.root,
        task_name=args.task_name,
        no_disarm=args.no_disarm,
        no_notify=args.no_notify,
        force_run=args.force_run,
    )
    if sys.stdout is not None:
        print(json.dumps(res, indent=2))
    return 0 if res.get("action") != "error" else 1


if __name__ == "__main__":
    raise SystemExit(main())
