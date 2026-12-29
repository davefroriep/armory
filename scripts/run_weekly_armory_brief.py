#!/usr/bin/env python3
r"""
Weekly Armory S&C Brief Runner (`ArmoryFit_Weekly_SC_Brief`, Sundays 08:00 AM)
==============================================================================
Deterministic Windows Scheduled Task replacing the retired Antigravity sidecar
(`weekly-armory-brief`).

Workflow:
  1. Runs `weekly_sc_brief.py --sync-rhr --days 14` to keep Intervals.icu RHR fresh.
  2. Builds verified 7d vs 30d workout/workday/HR telemetry via `weekly_sc_brief.build_report_data`.
  3. Generates a concise, grounded plain-English Sunday coaching brief using `gemini-flash-latest`
     (strictly honoring Dave's clinical & UI rules: zero unsolicited knee/neck disclaimers,
     zero blended session tonnage, RPE 3-10 only, grounded strictly in verified metrics).
  4. Saves the brief to `S:\ArmoryCam\audits\weekly_brief_<YYYY-MM-DD>.md` and delivers
     HTML Gmail + `ntfy` push via `weekly_sc_brief.py --deliver`.
"""

from __future__ import annotations

import argparse
from datetime import date
import json
import logging
import logging.handlers
import os
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import weekly_sc_brief as wsb

CAM_ROOT = Path(os.environ.get("ARMORY_CAM_ROOT", r"S:\ArmoryCam"))
AUDITS_DIR = CAM_ROOT / "audits"
TTS_SECRETS_PATH = CAM_ROOT / "tts_secrets.json"
LOG_PATH = CAM_ROOT / "logs" / "weekly_armory_brief.log"
PYTHON_EXE = Path(r"C:\Python314\python.exe") if Path(r"C:\Python314\python.exe").is_file() else Path(sys.executable)
GEMINI_MODEL = "gemini-flash-latest"


def _get_logger() -> logging.Logger:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("weekly_armory_brief")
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


def _send_error_ntfy(err_msg: str) -> None:
    try:
        req = urllib.request.Request(
            f"https://ntfy.sh/{wsb.NTFY_TOPIC}",
            data=f"ArmoryFit_Weekly_SC_Brief (Sunday 08:00) failed:\n{err_msg[:400]}".encode("utf-8"),
            headers={
                "Title": "Weekly Armory Brief Error",
                "Priority": "high",
                "Tags": "warning,bar_chart",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
    except Exception:
        pass


def _strip_tonnage_from_report(rep: dict[str, Any]) -> dict[str, Any]:
    """Remove blended session volume_lb so the model never cites blended session tonnage."""
    clean = json.loads(json.dumps(rep))
    for act in clean.get("activities") or []:
        st = act.get("strength")
        if isinstance(st, dict):
            st.pop("volume_lb", None)
    return clean


def _call_gemini_brief(api_key: str, rep_clean: dict[str, Any], today_str: str) -> dict[str, Any]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={api_key}"
    prompt = (
        f"You are Dave Froriep's Armory Fit S&C Coach writing his Sunday Morning Brief for {today_str}.\n"
        "Athlete profile: 44 y.o. male GC/site manager (14k-20k daily steps), FTP 182 W, HRmax 186 bpm, "
        "Phase 1 6-step rolling block preparing for 2027 Disney 10K (Galloway run-walk), Tough Ruck Boston 26.2 mi (35 lb), "
        "and Escape the Cape Triathlon.\n\n"
        "STRICT NON-NEGOTIABLE RULES:\n"
        "1. Ground every single number strictly in the verified JSON telemetry below — zero invented stats.\n"
        "2. NEVER mention blended session tonnage (e.g. '21,000 lb total volume'). Report hard working sets, PRs, RPE (3-10 scale, never RIR), watts, HR, and Z5-Z7 minutes.\n"
        "3. NEVER inject unsolicited knee or neck disclaimers/cautions.\n"
        "4. Plain-English, zero fluff, no hype words ('huge', 'crushed', 'rock-solid').\n"
        "5. Structure briefMarkdown cleanly with:\n"
        "   - **Overview & Top Callouts**\n"
        "   - **Training Recap** (Strength sets/PRs/RPE + Cardio Z5/Z2 watts, HR, duration)\n"
        "   - **Workday Load vs. Quiet HR Floor** (non-workout jobsite strain, steps, weight trend, fatigue check)\n"
        "   - **Next Week Focus** (1-3 crisp actionable takeaways)\n"
        "6. ntfyBody: concise 2-3 line plain-text summary (<=260 chars).\n\n"
        f"VERIFIED_TELEMETRY_JSON:\n{json.dumps(rep_clean, indent=2)}\n"
    )
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.25,
            "responseMimeType": "application/json",
            "responseSchema": {
                "type": "OBJECT",
                "properties": {
                    "briefMarkdown": {"type": "STRING"},
                    "ntfyTitle": {"type": "STRING"},
                    "ntfyBody": {"type": "STRING"},
                },
                "required": ["briefMarkdown", "ntfyTitle", "ntfyBody"],
            },
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    parts = data["candidates"][0]["content"]["parts"]
    raw_txt = "".join(str(p.get("text") or "") for p in parts).strip()
    return json.loads(raw_txt)


def main(argv: list[str] | None = None) -> int:
    log = _get_logger()
    ap = argparse.ArgumentParser(description="Sunday Weekly Armory S&C Brief Runner")
    ap.add_argument("--dry-run", action="store_true", help="Generate brief and test rendering without sending email/ntfy")
    ap.add_argument("--skip-sync-rhr", action="store_true", help="Skip --sync-rhr step")
    args = ap.parse_args(argv)

    today_str = date.today().isoformat()
    try:
        log.info("Starting Weekly Armory S&C Brief for %s (dry_run=%s)", today_str, args.dry_run)
        if not args.skip_sync_rhr:
            sync_ns = argparse.Namespace(days=14, force=False, dry_run=args.dry_run)
            wsb.cmd_sync_rhr(sync_ns)

        rep = wsb.build_report_data(days=7, baseline_days=30)
        rep_clean = _strip_tonnage_from_report(rep)

        api_key = _load_gemini_key()
        gen = _call_gemini_brief(api_key, rep_clean, today_str)
        md_text = str(gen.get("briefMarkdown") or "").strip()
        if not md_text:
            raise RuntimeError("Gemini returned empty briefMarkdown")
        ntfy_title = str(gen.get("ntfyTitle") or f"Weekly Armory Brief — {today_str}").strip()[:80]
        ntfy_body = str(gen.get("ntfyBody") or "Your Sunday Armory S&C Brief is in Gmail.").strip()[:320]

        AUDITS_DIR.mkdir(parents=True, exist_ok=True)
        out_md = AUDITS_DIR / f"weekly_brief_{today_str}.md"
        out_md.write_text(md_text + "\n", encoding="utf-8")

        subject = f"Weekly Armory S&C Brief — {today_str}"
        deliver_cmd = [
            str(PYTHON_EXE),
            str(SCRIPT_DIR / "weekly_sc_brief.py"),
            "--deliver",
            "--subject",
            subject,
            "--ntfy-title",
            ntfy_title,
            "--ntfy-body",
            ntfy_body,
            "--body-file",
            str(out_md),
        ]
        if args.dry_run:
            deliver_cmd.append("--dry-run")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(deliver_cmd, capture_output=True, text=True, timeout=45, creationflags=creationflags)
        if res.returncode != 0:
            raise RuntimeError(f"weekly_sc_brief.py --deliver failed (rc={res.returncode}): {res.stderr or res.stdout}")

        log.info("Completed Weekly Armory S&C Brief -> %s (dry_run=%s)", out_md, args.dry_run)
        print(res.stdout.strip())
        return 0
    except Exception as exc:
        log.exception("Weekly Armory S&C Brief failed: %s", exc)
        if not args.dry_run:
            _send_error_ntfy(f"{type(exc).__name__}: {exc}")
        print(f"[ERROR] Weekly Armory S&C Brief failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
