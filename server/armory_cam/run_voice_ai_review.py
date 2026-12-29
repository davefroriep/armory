#!/usr/bin/env python3
r"""
Armory Voice Audit AI Sanity Review (`ArmoryVoiceAIReview`, Daily 06:45 AM)
==========================================================================
Deterministic Windows Scheduled Task replacing the retired Antigravity sidecar
(`armory-voice-audit-review`).

Behavior:
  - Exits cleanly in <0.1s with 0 API calls when `S:\ArmoryCam\audits\pending_ai_review.json`
    does not exist (rest nights & 100% clean nights).
  - When `pending_ai_review.json` exists:
      1. Loads the pending review payload, linked voice audit report JSON/MD, and
         same-day `voice_events.jsonl` summary.
      2. Calls `gemini-flash-latest` (structured JSON response) using the funded
         `GEMINI_API_KEY` / `S:\ArmoryCam\tts_secrets.json` (`geminiKey`).
      3. Applies `--apply-pending-tune` ONLY when Gemini explicitly approves the
         evidence-backed delta (`approveTune: true` + non-empty `proposedDelta`).
      4. Updates the queued 07:30 AM `ntfy` digest via `--set-review-verdict` so
         Dave receives a plain-English root-cause verdict and approve/veto decision.
"""

from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
CAM_ROOT = Path(os.environ.get("ARMORY_CAM_ROOT", r"S:\ArmoryCam"))
AUDITS_DIR = CAM_ROOT / "audits"
PENDING_REVIEW_PATH = AUDITS_DIR / "pending_ai_review.json"
VOICE_EVENTS_PATH = CAM_ROOT / "logs" / "voice_events.jsonl"
TTS_SECRETS_PATH = CAM_ROOT / "tts_secrets.json"
LOG_PATH = CAM_ROOT / "logs" / "voice_ai_review.log"
AUDIT_SCRIPT = SCRIPT_DIR / "nightly_voice_audit.py"
PYTHON_EXE = Path(r"C:\Python314\python.exe") if Path(r"C:\Python314\python.exe").is_file() else Path(sys.executable)
GEMINI_MODEL = "gemini-flash-latest"
NTFY_TOPIC = "FroriepAntigravity"


def _get_logger() -> logging.Logger:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("armory_voice_ai_review")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fh = logging.handlers.RotatingFileHandler(
        LOG_PATH, maxBytes=2 * 1024 * 1024, backupCount=2, encoding="utf-8"
    )
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    logger.addHandler(fh)
    return logger


def _load_gemini_key() -> str:
    env_k = os.environ.get("GEMINI_API_KEY", "").strip()
    if env_k:
        return env_k
    if TTS_SECRETS_PATH.is_file():
        doc = json.loads(TTS_SECRETS_PATH.read_text(encoding="utf-8"))
        k = str(doc.get("geminiKey") or "").strip()
        if k:
            return k
    raise RuntimeError("Missing GEMINI_API_KEY env var and tts_secrets.json geminiKey")


def _send_error_ntfy(msg: str) -> None:
    try:
        req = urllib.request.Request(
            f"https://ntfy.sh/{NTFY_TOPIC}",
            data=f"ArmoryVoiceAIReview (06:45 AM) failed:\n{msg[:400]}".encode("utf-8"),
            headers={
                "Title": "Armory Voice AI Review Error",
                "Priority": "high",
                "Tags": "warning,microphone",
                "Click": "http://192.168.1.152:8766/voice-audit",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
    except Exception:
        pass


def _call_gemini_json(api_key: str, prompt_text: str) -> dict[str, Any]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={api_key}"
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt_text}]}],
        "generationConfig": {
            "temperature": 0.15,
            "responseMimeType": "application/json",
            "responseSchema": {
                "type": "OBJECT",
                "properties": {
                    "approveTune": {"type": "BOOLEAN"},
                    "verdictTitle": {"type": "STRING"},
                    "verdictBody": {"type": "STRING"},
                    "verdictTags": {"type": "STRING"},
                    "reasoning": {"type": "STRING"},
                },
                "required": ["approveTune", "verdictTitle", "verdictBody", "verdictTags", "reasoning"],
            },
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    parts = data["candidates"][0]["content"]["parts"]
    raw_txt = "".join(str(p.get("text") or "") for p in parts).strip()
    return json.loads(raw_txt)


def _load_day_voice_events(date_str: str, limit: int = 80) -> list[dict[str, Any]]:
    if not VOICE_EVENTS_PATH.is_file():
        return []
    out: list[dict[str, Any]] = []
    for line in VOICE_EVENTS_PATH.read_text(encoding="utf-8", errors="ignore").splitlines():
        if not line.strip():
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        ts_iso = str(ev.get("ts") or ev.get("iso") or "")
        if date_str and ts_iso and not ts_iso.startswith(date_str):
            continue
        out.append(ev)
    return out[-limit:]


def main(argv: list[str] | None = None) -> int:
    log = _get_logger()
    ap = argparse.ArgumentParser(description="Armory Voice Audit AI Sanity Review")
    ap.add_argument("--dry-run", action="store_true", help="Analyze without applying tuning or mutating pending files")
    args = ap.parse_args(argv)

    if not PENDING_REVIEW_PATH.is_file():
        print("No pending voice audit anomalies — exiting cleanly.")
        return 0

    try:
        pending = json.loads(PENDING_REVIEW_PATH.read_text(encoding="utf-8"))
        target_date = str(pending.get("date") or "")
        log.info("Reviewing pending voice audit anomalies for %s (dry_run=%s)", target_date, args.dry_run)

        report_json_p = Path(str(pending.get("reportJson") or ""))
        report_md_p = Path(str(pending.get("reportMd") or ""))
        report_md = report_md_p.read_text(encoding="utf-8", errors="replace")[:12000] if report_md_p.is_file() else ""
        report_summary: dict[str, Any] = {}
        if report_json_p.is_file():
            raw_r = json.loads(report_json_p.read_text(encoding="utf-8"))
            report_summary = {
                k: raw_r.get(k)
                for k in ("date", "audioMinutes", "refCoveragePct", "scorecard", "commands", "anomalies", "afterAction", "tuning", "lineInVeto")
                if k in raw_r
            }

        day_events = _load_day_voice_events(target_date, limit=60)
        proposed_delta = pending.get("proposedDelta") or {}

        prompt = (
            "You are a conservative voice-pipeline engineer auditing Dave's overnight Armory Fit gym voice report.\n"
            "Analyze the grounded JSON data and markdown summary below and return strict JSON.\n\n"
            "RULES:\n"
            "1. Only set approveTune=true if proposedDelta is non-empty AND the evidence clearly shows genuine missed commands or false triggers that the proposed parameter delta fixes without hurting recall.\n"
            "2. If misses or false ducks appear to be TV/movie dialogue hallucinations, weak Line-In, or single noisy outlier events, VETO tuning (approveTune=false).\n"
            "3. verdictTitle: short <=60 chars (e.g. 'Voice Audit 2026-12-29: 5/6 caught (Tune Vetoed)').\n"
            "4. verdictBody: crisp 3-4 line plain-English summary covering (a) true command catch rate, (b) root cause of any miss/false-trigger/AEC issue, and (c) tuning approved vs vetoed.\n"
            "5. verdictTags: comma-separated ntfy tags (e.g. 'microphone,white_check_mark' or 'microphone,warning').\n\n"
            f"PENDING_REVIEW:\n{json.dumps(pending, indent=2)}\n\n"
            f"REPORT_SUMMARY:\n{json.dumps(report_summary, indent=2)[:12000]}\n\n"
            f"RECENT_EVENTS:\n{json.dumps(day_events, indent=2)[:8000]}\n\n"
            f"REPORT_MD_EXCERPT:\n{report_md[:6000]}\n"
        )

        api_key = _load_gemini_key()
        verdict = _call_gemini_json(api_key, prompt)
        approve = bool(verdict.get("approveTune")) and bool(proposed_delta)
        v_title = str(verdict.get("verdictTitle") or f"Voice Audit {target_date}").strip()[:80]
        v_body = str(verdict.get("verdictBody") or "").strip()[:900]
        v_tags = str(verdict.get("verdictTags") or "microphone,white_check_mark").strip()[:60]
        log.info("Gemini verdict for %s: approveTune=%s | title=%s | reason=%s", target_date, approve, v_title, str(verdict.get("reasoning") or "")[:300])

        if args.dry_run:
            print(json.dumps({"dryRun": True, "approveTune": approve, "verdict": verdict}, indent=2))
            return 0

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if approve:
            r_apply = subprocess.run(
                [str(PYTHON_EXE), str(AUDIT_SCRIPT), "--apply-pending-tune"],
                capture_output=True,
                text=True,
                timeout=60,
                creationflags=creationflags,
            )
            log.info("--apply-pending-tune rc=%d out=%s", r_apply.returncode, (r_apply.stdout or r_apply.stderr)[:300])
            if r_apply.returncode != 0:
                v_body += "\n(Note: auto-apply failed; live config unchanged.)"

        r_ver = subprocess.run(
            [
                str(PYTHON_EXE),
                str(AUDIT_SCRIPT),
                "--set-review-verdict",
                "--verdict-title",
                v_title,
                "--verdict-body",
                v_body,
                "--verdict-tags",
                v_tags,
            ],
            capture_output=True,
            text=True,
            timeout=60,
            creationflags=creationflags,
        )
        if r_ver.returncode != 0:
            raise RuntimeError(f"--set-review-verdict failed (rc={r_ver.returncode}): {r_ver.stderr or r_ver.stdout}")
        log.info("Updated 07:30 morning digest cleanly for %s.", target_date)
        print(json.dumps({"ok": True, "date": target_date, "approveTune": approve, "title": v_title}, indent=2))
        return 0
    except Exception as exc:
        log.exception("ArmoryVoiceAIReview failed: %s", exc)
        if not args.dry_run:
            _send_error_ntfy(f"{type(exc).__name__}: {exc}")
        print(f"[ERROR] ArmoryVoiceAIReview failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
