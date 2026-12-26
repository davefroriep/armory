"""Polar H10 Forever Diagnostic Ledger & Trend Analyzer.

Merges:
  1. Existing forever ledger (`J:\\My Drive\\Backups\\ArmoryFit Backup\\polar_forever_log.jsonl`)
  2. Live phone DriveSync export (`J:\\My Drive\\Backups\\ArmoryFit Backup\\polar-forever-log.jsonl`)
     containing BLE Sensor Contact flags, GATT disconnects, watchdog reconnects, battery %, and FW rev
  3. Recent Intervals.icu TCX files (optional `--sync-days N`) for any session not yet logged from phone

Usage:
  python scripts/polar_health_audit.py
  python scripts/polar_health_audit.py --sync-days 14
"""
from __future__ import annotations

import argparse
import base64
import datetime
import gzip
import json
import os
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

BACKUP_DIR = Path(r"J:\My Drive\Backups\ArmoryFit Backup")
LEDGER_PATH = BACKUP_DIR / "polar_forever_log.jsonl"
PHONE_EXPORT_PATH = BACKUP_DIR / "polar-forever-log.jsonl"
CREDS_PATH = Path(r"C:\Users\davef\.gemini\config\skills\intervals-icu\intervals_creds.json")


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict) and obj.get("id"):
                out.append(obj)
        except json.JSONDecodeError:
            continue
    return out


def normalize_key(entry: dict[str, Any]) -> str:
    raw = str(entry.get("id") or "").strip()
    return raw[7:] if raw.startswith("armory-") else raw


def merge_entries(base: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_key: dict[str, dict[str, Any]] = {}
    for e in base:
        by_key[normalize_key(e)] = dict(e)
    for e in incoming:
        k = normalize_key(e)
        prev = by_key.get(k)
        # Prefer richer phone `armory_live` record over `intervals_backfill`, preserving any manual note.
        if prev is None or (prev.get("source") != "armory_live" and e.get("source") == "armory_live"):
            merged = dict(e)
            if prev and prev.get("note") and not merged.get("note"):
                merged["note"] = prev["note"]
            by_key[k] = merged
        elif prev and e.get("source") == "armory_live":
            merged = dict(e)
            if prev.get("note") and not merged.get("note"):
                merged["note"] = prev["note"]
            by_key[k] = merged
    return sorted(by_key.values(), key=lambda x: (str(x.get("date") or ""), int(x.get("startEpochMs") or 0), str(x.get("startLocal") or "")))


def fetch_recent_intervals(days: int) -> list[dict[str, Any]]:
    if not CREDS_PATH.exists():
        return []
    creds = json.loads(CREDS_PATH.read_text(encoding="utf-8"))
    aid = creds["athlete_id"]
    auth = base64.b64encode(f"API_KEY:{creds['api_key']}".encode()).decode()

    def api_raw(path: str) -> bytes:
        req = urllib.request.Request(
            f"https://intervals.icu/api/v1/{path}",
            headers={"Authorization": f"Basic {auth}", "User-Agent": "ArmoryFit/1.0"},
        )
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.read()

    newest = datetime.date.today() + datetime.timedelta(days=1)
    oldest = datetime.date.today() - datetime.timedelta(days=max(1, days))
    acts = json.loads(api_raw(f"athlete/{aid}/activities?oldest={oldest}&newest={newest}").decode())
    ns = {"tcx": "http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2"}
    out: list[dict[str, Any]] = []
    for a in acts:
        if a.get("file_type") != "tcx":
            continue
        raw = api_raw(f"activity/{a['id']}/file")
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        try:
            root = ET.fromstring(raw.decode("utf-8", errors="replace"))
        except Exception:
            continue
        tps = root.findall(".//tcx:Trackpoint", ns)
        if len(tps) < 60:
            continue
        hrs = []
        for tp in tps:
            el = tp.find("tcx:HeartRateBpm/tcx:Value", ns)
            hrs.append(int(float(el.text)) if el is not None and el.text else 0)
        first_valid = next((i for i, h in enumerate(hrs) if h > 30), len(hrs))
        last_valid = len(hrs) - 1 - next((i for i, h in enumerate(reversed(hrs)) if h > 30), len(hrs))
        mid_runs = []
        i = first_valid
        while i <= last_valid:
            if hrs[i] <= 30:
                j = i
                while j <= last_valid and hrs[j] <= 30:
                    j += 1
                mid_runs.append((i, j - i))
                i = j
            else:
                i += 1
        mid_sec = sum(ln for _, ln in mid_runs)
        jumps = sum(
            1
            for k in range(max(1, first_valid + 1), last_valid + 1)
            if hrs[k] > 30 and hrs[k - 1] > 30 and abs(hrs[k] - hrs[k - 1]) >= 8
        )
        span = max(0, last_valid - first_valid + 1)
        valid_pct = round(100.0 * (1.0 - mid_sec / max(1, span)), 2) if span > 0 else 0.0
        out.append({
            "id": a.get("external_id") or a["id"],
            "activityId": a["id"],
            "date": a["start_date_local"][:10],
            "startLocal": a["start_date_local"],
            "type": a.get("type"),
            "name": a.get("name"),
            "durationSec": len(hrs),
            "activeHrSpanSec": span,
            "midDropoutCount": len(mid_runs),
            "midDropoutSec": mid_sec,
            "midDropoutRuns": mid_runs[:10],
            "jumpsGe8": jumps,
            "validHrPct": valid_pct,
            "avgHr": a.get("average_heartrate"),
            "maxHr": a.get("max_heartrate"),
            "batteryStartPct": None,
            "batteryEndPct": None,
            "bleDisconnects": None,
            "contactLossCount": None,
            "source": "intervals_backfill",
        })
    return out


def summarize(entries: list[dict[str, Any]], label: str) -> str:
    if not entries:
        return f"{label:10s}: 0 sessions"
    clean = sum(
        1
        for e in entries
        if (e.get("midDropoutCount") or 0) == 0
        and (e.get("bleDisconnects") or 0) == 0
        and (e.get("watchdogReconnects") or 0) == 0
    )
    hours = sum((e.get("activeHrSpanSec") or e.get("durationSec") or 0) for e in entries) / 3600.0
    drops = sum(e.get("midDropoutCount") or 0 for e in entries)
    drop_sec = sum(e.get("midDropoutSec") or 0 for e in entries)
    ble = sum((e.get("bleDisconnects") or 0) + (e.get("watchdogReconnects") or 0) for e in entries)
    contact = sum(e.get("contactLossCount") or 0 for e in entries)
    avg_valid = sum(float(e.get("validHrPct") or 0) for e in entries) / len(entries)
    return (
        f"{label:10s}: {len(entries):2d} sess ({hours:4.1f}h) | clean {clean}/{len(entries)} ({round(100*clean/len(entries)):3d}%) "
        f"| valid {avg_valid:6.2f}% | drops={drops:2d} ({drop_sec:4d}s) | contact={contact} ble={ble}"
    )


def main() -> None:
    ap = argparse.ArgumentParser(description="Polar H10 Forever Log & Trend Auditor")
    ap.add_argument("--sync-days", type=int, default=0, help="Also pull last N days from Intervals.icu TCX")
    ap.add_argument("--recent", type=int, default=12, help="Show last N sessions")
    args = ap.parse_args()

    ledger = load_jsonl(LEDGER_PATH)
    phone = load_jsonl(PHONE_EXPORT_PATH)
    merged = merge_entries(ledger, phone)
    if args.sync_days > 0:
        merged = merge_entries(merged, fetch_recent_intervals(args.sync_days))

    if merged != ledger and BACKUP_DIR.exists():
        LEDGER_PATH.write_text("\n".join(json.dumps(e) for e in merged) + ("\n" if merged else ""), encoding="utf-8")

    today = datetime.date.today()
    d7 = (today - datetime.timedelta(days=7)).isoformat()
    d30 = (today - datetime.timedelta(days=30)).isoformat()
    w7 = [e for e in merged if str(e.get("date") or "") >= d7]
    w30 = [e for e in merged if str(e.get("date") or "") >= d30]
    post_gel = [e for e in merged if str(e.get("date") or "") >= "2026-12-05"]
    pre_gel = [e for e in merged if str(e.get("date") or "") < "2026-12-05"]

    print(f"=== POLAR H10 FOREVER LOG ({len(merged)} sessions | {LEDGER_PATH}) ===")
    print(summarize(w7, "Last 7d"))
    print(summarize(w30, "Last 30d"))
    print(summarize(post_gel, "Post-Dec5"))
    print(summarize(pre_gel, "Pre-Dec5"))
    print(summarize(merged, "All-Time"))

    batt = [
        (e.get("date"), e.get("batteryEndPct") if e.get("batteryEndPct") is not None else e.get("batteryStartPct"))
        for e in merged
        if (e.get("batteryEndPct") is not None or e.get("batteryStartPct") is not None)
    ]
    if batt:
        print(f"Battery log ({len(batt)} pts): latest={batt[-1][1]}% ({batt[-1][0]})")

    print(f"\n=== LAST {min(args.recent, len(merged))} SESSIONS ===")
    for e in merged[-args.recent:]:
        b = e.get("batteryEndPct") if e.get("batteryEndPct") is not None else e.get("batteryStartPct")
        b_str = f"{b}%" if b is not None else "--"
        ble = (e.get("bleDisconnects") or 0) + (e.get("watchdogReconnects") or 0)
        print(
            f"  {e.get('date')} | {str(e.get('equipment') or e.get('type'))[:10]:10s} | {str(e.get('name'))[:26]:26s} "
            f"| valid={float(e.get('validHrPct') or 0):6.2f}% | drops={e.get('midDropoutCount',0)}({e.get('midDropoutSec',0)}s) "
            f"| ble={ble} | batt={b_str} | {e.get('source')}"
        )


if __name__ == "__main__":
    main()
