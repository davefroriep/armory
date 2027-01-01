#!/usr/bin/env python3
r"""
OptiPlex Serialized Nightly Maintenance Pipeline (`OptiPlex_Nightly_Pipeline`, 01:00 AM)
========================================================================================
Eliminates overnight 4 GB GTX 1650 VRAM and spinning S:\ HDD collisions by running all
4 overnight batch jobs sequentially under a single PID-validated lockfile
(`S:\ArmoryCam\.gpu_batch.lock`, also respected by `OptiPlex_PhoneSync_Backfill`):

  Stage 1: `nightly_motion_compactor.py --date all-past`
  Stage 2: `nightly_clip_audit.py --auto-queue --stage-backfills --hybrid-model yolo11x-pose.pt`
  Stage 3: `nightly_voice_audit.py --date yesterday --propose-only`
  Stage 4: `C:\Users\davef\Tools\dr_backup\run_optiplex_dr_backup.py` (always runs even if
           an earlier audit stage fails, after releasing `.gpu_batch.lock`)
"""

from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import json
import logging
import logging.handlers
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
CAM_ROOT = Path(os.environ.get("ARMORY_CAM_ROOT", r"S:\ArmoryCam"))
LOG_DIR = CAM_ROOT / "logs"
PIPELINE_LOG = LOG_DIR / "nightly_pipeline.log"
GPU_LOCK_PATH = CAM_ROOT / ".gpu_batch.lock"
DR_BACKUP_SCRIPT = Path(r"C:\Users\davef\Tools\dr_backup\run_optiplex_dr_backup.py")
PYTHON_EXE = Path(r"C:\Python314\python.exe") if Path(r"C:\Python314\python.exe").is_file() else Path(sys.executable)
NTFY_TOPIC = "FroriepAntigravity"


def _now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            k32 = ctypes.windll.kernel32
            h = k32.OpenProcess(0x1000, False, int(pid))
            if not h:
                return ctypes.GetLastError() == 5
            try:
                code = ctypes.c_ulong()
                if k32.GetExitCodeProcess(h, ctypes.byref(code)):
                    return int(code.value) == 259  # STILL_ACTIVE
                return True
            finally:
                k32.CloseHandle(h)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _configure_log() -> logging.Logger:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("optiplex_nightly_pipeline")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fh = logging.handlers.RotatingFileHandler(
        PIPELINE_LOG, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    logger.addHandler(fh)
    return logger


def acquire_gpu_batch_lock(lock_path: Path = GPU_LOCK_PATH, stage: str = "pipeline") -> bool:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    if lock_path.is_file():
        try:
            old = json.loads(lock_path.read_text(encoding="utf-8"))
            old_pid = int(old.get("pid") or 0)
            if old_pid > 0 and old_pid != os.getpid() and _pid_alive(old_pid):
                return False
        except Exception:
            pass
    payload = {
        "pid": os.getpid(),
        "stage": stage,
        "startedAt": _now_iso(),
    }
    tmp = lock_path.with_name(f".{lock_path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, lock_path)
    return True


def update_gpu_batch_lock_stage(stage: str, lock_path: Path = GPU_LOCK_PATH) -> None:
    try:
        payload = {"pid": os.getpid(), "stage": stage, "updatedAt": _now_iso()}
        tmp = lock_path.with_name(f".{lock_path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, lock_path)
    except OSError:
        pass


def release_gpu_batch_lock(lock_path: Path = GPU_LOCK_PATH) -> None:
    try:
        if lock_path.is_file():
            doc = json.loads(lock_path.read_text(encoding="utf-8"))
            if int(doc.get("pid") or 0) == os.getpid():
                lock_path.unlink(missing_ok=True)
    except Exception:
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            pass


def _rotate_if_large(path: Path, max_bytes: int = 5 * 1024 * 1024) -> None:
    try:
        if path.is_file() and path.stat().st_size > max_bytes:
            prev = path.with_name(path.name + ".prev")
            if prev.exists():
                prev.unlink()
            path.rename(prev)
    except OSError:
        pass


def _send_failure_ntfy(failures: list[dict[str, Any]], total_sec: float) -> None:
    lines = [f"OptiPlex Nightly Pipeline completed in {total_sec / 60.0:.1f}m with {len(failures)} stage failure(s):"]
    for f in failures:
        lines.append(f"• {f['name']}: exit={f['rc']} ({f['elapsedSec']:.0f}s)")
    try:
        req = urllib.request.Request(
            f"https://ntfy.sh/{NTFY_TOPIC}",
            data="\n".join(lines).encode("utf-8"),
            headers={
                "Title": f"OptiPlex Nightly Pipeline Error ({len(failures)} stage)",
                "Priority": "high",
                "Tags": "warning,night_with_stars",
                "Click": "http://192.168.1.152:8788/",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
    except Exception:
        pass


def _run_stage(
    name: str,
    cmd: list[str],
    stage_log: Path,
    timeout_sec: int,
    log: logging.Logger,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    log.info("=== Stage %s START: %s ===", name, " ".join(cmd))
    if dry_run:
        log.info("=== Stage %s DRY-RUN OK ===", name)
        return {"name": name, "ok": True, "rc": 0, "elapsedSec": 0.0, "dryRun": True}
    _rotate_if_large(stage_log)
    stage_log.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        with stage_log.open("ab") as lf:
            banner = f"\n--- [OptiPlex_Nightly_Pipeline] {_now_iso()} START {name} ---\n".encode("utf-8")
            lf.write(banner)
            lf.flush()
            proc = subprocess.run(
                cmd,
                stdout=lf,
                stderr=subprocess.STDOUT,
                timeout=timeout_sec,
                creationflags=creationflags,
            )
            rc = int(proc.returncode)
    except subprocess.TimeoutExpired:
        rc = -9
        log.error("Stage %s TIMED OUT after %ds!", name, timeout_sec)
    except Exception as exc:
        rc = -1
        log.exception("Stage %s failed to launch: %s", name, exc)
    elapsed = round(time.monotonic() - t0, 1)
    log.info("=== Stage %s DONE: rc=%d elapsed=%.1fs ===", name, rc, elapsed)
    return {"name": name, "ok": rc == 0, "rc": rc, "elapsedSec": elapsed}


def main(argv: list[str] | None = None) -> int:
    log = _configure_log()
    ap = argparse.ArgumentParser(description="OptiPlex Serialized Nightly Pipeline")
    ap.add_argument("--dry-run", action="store_true", help="Log stages & test lock without executing jobs")
    ap.add_argument("--skip-dr", action="store_true", help="Skip Stage 4 DR backup")
    args = ap.parse_args(argv)

    if not acquire_gpu_batch_lock(GPU_LOCK_PATH, stage="starting"):
        log.warning("Another nightly pipeline already holds %s — exiting cleanly.", GPU_LOCK_PATH)
        return 0

    t_all = time.monotonic()
    results: list[dict[str, Any]] = []
    gpu_stages = [
        (
            "1_motion_compactor",
            [str(PYTHON_EXE), str(SCRIPT_DIR / "nightly_motion_compactor.py"), "--date", "all-past"],
            LOG_DIR / "nightly_motion_compact.log",
            4 * 3600,
        ),
        (
            "2_clip_audit",
            [
                str(PYTHON_EXE),
                str(SCRIPT_DIR / "nightly_clip_audit.py"),
                "--auto-queue",
                "--stage-backfills",
                "--hybrid-model",
                "yolo11x-pose.pt",
            ],
            LOG_DIR / "nightly_clip_audit.log",
            2 * 3600,
        ),
        (
            "3_voice_audit",
            [str(PYTHON_EXE), str(SCRIPT_DIR / "nightly_voice_audit.py"), "--date", "yesterday", "--propose-only"],
            LOG_DIR / "nightly_voice_audit.log",
            2 * 3600,
        ),
    ]

    try:
        for s_name, s_cmd, s_log, s_tmo in gpu_stages:
            update_gpu_batch_lock_stage(s_name, GPU_LOCK_PATH)
            results.append(_run_stage(s_name, s_cmd, s_log, s_tmo, log, dry_run=args.dry_run))
    finally:
        # Always release GPU lock BEFORE Stage 4 (DR Backup uses 0 GPU) and on any crash
        release_gpu_batch_lock(GPU_LOCK_PATH)

    if not args.skip_dr:
        dr_log = LOG_DIR / "nightly_dr_backup.log"
        results.append(
            _run_stage(
                "4_dr_backup",
                [str(PYTHON_EXE), str(DR_BACKUP_SCRIPT)],
                dr_log,
                3600,
                log,
                dry_run=args.dry_run,
            )
        )

    total_sec = round(time.monotonic() - t_all, 1)
    failures = [r for r in results if not r["ok"]]
    summary = {
        "completedAt": _now_iso(),
        "totalSec": total_sec,
        "ok": len(failures) == 0,
        "stages": results,
    }
    try:
        (LOG_DIR / "nightly_pipeline_last.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass

    log.info("Nightly Pipeline finished in %.1fs (ok=%s, failures=%d)", total_sec, summary["ok"], len(failures))
    if failures and not args.dry_run:
        _send_failure_ntfy(failures, total_sec)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
