#!/usr/bin/env python3
"""
Weekly Armory Fit S&C & Workday Telemetry Brief + Daily Quiet Resting HR Sync.

Subcommands:
  --sync-rhr   Compute daily quiet 10-min HR floor from Health Sync CSVs and push to Intervals.icu Wellness.
  --report     Analyze last 7 days vs 30-day rolling baseline (workouts + jobsite strain + milestones).
  --deliver    Render Markdown brief to mobile-friendly HTML email (Gmail SMTP) and send ntfy push.
"""

from __future__ import annotations

import argparse
import base64
import calendar
import csv
from collections import defaultdict
from datetime import date, datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import glob
import html
import json
import os
from pathlib import Path
import re
import smtplib
import socket
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HEALTH_SYNC_DIR = Path(r"J:\My Drive\Health Sync\Health Sync Heart rate")
HEALTH_SYNC_SLEEP_DIR = Path(r"J:\My Drive\Health Sync\Health Sync Sleep")
INTERVALS_CREDS_PATH = Path(r"C:\Users\davef\.gemini\config\skills\intervals-icu\intervals_creds.json")
EMAIL_CONFIG_CANDIDATES = [
    Path(r"C:\Users\davef\.gemini\config\skills\email-reader\scripts\email_config.json"),
    Path(r"J:\My Drive\Misc\Health\Scripts\email_config.json"),
    Path(r"C:\Users\davef\.gemini\config\skills\ntfy-alerts\scripts\email_config.json"),
]
NTFY_TOPIC = "FroriepAntigravity"
RECIPIENT_EMAIL = "davefroriep@gmail.com"
USER_AGENT = "ArmoryFit/1.0"

_MONTH_NUM = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
_DAILY_DATE_RE = re.compile(r"\b(\d{4})[.\-](\d{2})[.\-](\d{2})\b")
_WEEKLY_DATE_RE = re.compile(r"\b(\d{1,2})-(\d{4})\b")
_MONTHLY_DATE_RE = re.compile(
    r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+(\d{4})\b",
    re.IGNORECASE,
)


def _warn(msg: str) -> None:
    print(f"[WARN] {msg}", file=sys.stderr)


def _csv_overlaps_window(
    filename: str,
    start_date: date,
    end_date: date,
    *,
    pad_before_days: int = 1,
    pad_after_days: int = 1,
) -> bool:
    """Return True if a Health Sync CSV filename could contain rows inside `[start_date, end_date]`."""
    win_lo = start_date - timedelta(days=pad_before_days)
    win_hi = end_date + timedelta(days=pad_after_days)

    m_day = _DAILY_DATE_RE.search(filename)
    if m_day:
        try:
            f_day = date(int(m_day.group(1)), int(m_day.group(2)), int(m_day.group(3)))
            return win_lo <= f_day <= win_hi
        except ValueError:
            return True

    m_wk = _WEEKLY_DATE_RE.search(filename)
    if m_wk:
        try:
            wk = int(m_wk.group(1))
            yr = int(m_wk.group(2))
            if 1 <= wk <= 54:
                approx_start = date(yr, 1, 1) + timedelta(days=(wk - 1) * 7)
                f_lo = approx_start - timedelta(days=10)
                f_hi = approx_start + timedelta(days=17)
                return f_lo <= win_hi and f_hi >= win_lo
        except ValueError:
            return True

    m_mo = _MONTHLY_DATE_RE.search(filename)
    if m_mo:
        mo = _MONTH_NUM.get(m_mo.group(1).lower())
        if mo is not None:
            try:
                yr = int(m_mo.group(2))
                last_dom = calendar.monthrange(yr, mo)[1]
                f_lo = date(yr, mo, 1)
                f_hi = date(yr, mo, last_dom)
                return f_lo <= win_hi and f_hi >= win_lo
            except ValueError:
                return True

    # Unknown filename shape: include conservatively so new export formats are never skipped.
    return True


def load_intervals_creds() -> tuple[str, str]:
    with INTERVALS_CREDS_PATH.open("r", encoding="utf-8") as f:
        data = json.load(f)
    return str(data["athlete_id"]), str(data["api_key"])


def intervals_request(
    method: str,
    path: str,
    api_key: str,
    payload: dict | None = None,
) -> dict | list | None:
    url = f"https://intervals.icu/api/v1{path}"
    auth = base64.b64encode(f"API_KEY:{api_key}".encode("utf-8")).decode("ascii")
    headers = {
        "Authorization": f"Basic {auth}",
        "User-Agent": USER_AGENT,
    }
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode("utf-8")

    retry_delays = (1.0, 2.0, 4.0)
    for attempt in range(len(retry_delays) + 1):
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw.strip() else None
        except urllib.error.HTTPError as exc:
            retryable = exc.code == 429 or (500 <= exc.code < 600)
            if not retryable or attempt >= len(retry_delays):
                raise
            delay = retry_delays[attempt]
            ra = exc.headers.get("Retry-After") if exc.headers else None
            if ra:
                try:
                    delay = max(delay, min(15.0, float(ra)))
                except ValueError:
                    pass
            _warn(
                f"Intervals.icu {method} {path} returned HTTP {exc.code}; "
                f"retrying in {delay:.1f}s ({attempt + 1}/{len(retry_delays)})"
            )
            time.sleep(delay)
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
            if attempt >= len(retry_delays):
                raise
            delay = retry_delays[attempt]
            _warn(
                f"Intervals.icu {method} {path} network error ({type(exc).__name__}: {exc}); "
                f"retrying in {delay:.1f}s ({attempt + 1}/{len(retry_delays)})"
            )
            time.sleep(delay)
    return None


def hhmm_to_min(hhmm: str) -> int:
    hh, mm = hhmm.split(":")[:2]
    return int(hh) * 60 + int(mm)


def load_health_sync_hr(start_date: date, end_date: date) -> dict[str, dict[int, int]]:
    """
    Load & deduplicate Health Sync 1-min HR CSVs across daily, weekly, and monthly files.
    Prefilters filenames by date window and logs malformed rows/files to stderr.
    Returns {YYYY-MM-DD: {minute_of_day: hr_bpm}}.
    """
    if not HEALTH_SYNC_DIR.exists():
        return {}
    start_str = start_date.isoformat()
    end_str = end_date.isoformat()
    files = sorted(glob.glob(str(HEALTH_SYNC_DIR / "Heart rate *.csv")))
    by_day: dict[str, dict[int, int]] = defaultdict(dict)
    for fpath in files:
        fname = os.path.basename(fpath)
        if not _csv_overlaps_window(fname, start_date, end_date, pad_before_days=1, pad_after_days=1):
            continue
        bad_rows = 0
        first_err = ""
        try:
            with open(fpath, "r", encoding="utf-8", errors="replace") as f:
                reader = csv.reader(f)
                next(reader, None)
                for row in reader:
                    if len(row) < 3:
                        continue
                    try:
                        day_raw = row[0].split()[0].replace(".", "-")
                        if not (start_str <= day_raw <= end_str):
                            continue
                        hhmm = row[1][:5]
                        hr = int(round(float(row[2])))
                        if 35 <= hr <= 210:
                            by_day[day_raw][hhmm_to_min(hhmm)] = hr
                    except Exception as exc:
                        bad_rows += 1
                        if not first_err:
                            first_err = f"{type(exc).__name__}: {exc}"
        except Exception as exc:
            _warn(f"Failed to read Health Sync HR CSV '{fname}': {type(exc).__name__}: {exc}")
            continue
        if bad_rows > 0:
            _warn(f"Skipped {bad_rows} malformed HR row(s) in '{fname}' (first: {first_err})")
    return by_day


def build_workout_windows(activities: list[dict]) -> dict[str, list[tuple[int, int]]]:
    """Build [start_min - 2, end_min + 5] exclusion windows per YYYY-MM-DD."""
    windows: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for act in activities:
        sdl = act.get("start_date_local") or ""
        if len(sdl) < 16:
            continue
        day = sdl[:10]
        try:
            start_min = hhmm_to_min(sdl[11:16])
        except Exception as exc:
            _warn(f"Skipping malformed activity timestamp '{sdl}': {exc}")
            continue
        dur_sec = act.get("elapsed_time") or act.get("moving_time") or 0
        dur_min = max(1, int(round(dur_sec / 60.0)))
        windows[day].append((max(0, start_min - 2), min(1440, start_min + dur_min + 5)))
    return windows


def in_workout(minute_of_day: int, day_windows: list[tuple[int, int]]) -> bool:
    return any(a <= minute_of_day <= b for a, b in day_windows)


def compute_quiet_10m(non_workout_pts: list[tuple[int, int]]) -> float | None:
    """
    Compute lowest 10-sample rolling average over near-contiguous points
    (10-point window spanning <= 15 minutes).
    """
    if len(non_workout_pts) < 10:
        return None
    best: float | None = None
    for i in range(len(non_workout_pts) - 9):
        t0 = non_workout_pts[i][0]
        t9 = non_workout_pts[i + 9][0]
        if t9 - t0 <= 15:
            avg = sum(p[1] for p in non_workout_pts[i : i + 10]) / 10.0
            if best is None or avg < best:
                best = avg
    return best


def load_health_sync_sleep_details(
    start_date: date,
    end_date: date,
) -> dict[str, dict]:
    """
    Parse Health Sync Sleep CSVs, deduplicate overlapping exports, and merge
    genuine split-night segments per wake date (YYYY-MM-DD).
    """
    if not HEALTH_SYNC_SLEEP_DIR.exists():
        return {}
    by_day_candidates: dict[str, list[dict]] = {}
    for fpath in sorted(glob.glob(str(HEALTH_SYNC_SLEEP_DIR / "Sleep *.csv"))):
        fname = os.path.basename(fpath)
        if not _csv_overlaps_window(fname, start_date, end_date, pad_before_days=2, pad_after_days=1):
            continue
        try:
            with open(fpath, "r", encoding="utf-8", errors="replace") as f:
                reader = csv.reader(f)
                next(reader, None)
                start_dt: datetime | None = None
                end_dt: datetime | None = None
                totals = {"light": 0, "deep": 0, "rem": 0, "awake": 0}
                for row in reader:
                    if len(row) < 4:
                        continue
                    dt = datetime.strptime(row[0].strip(), "%Y.%m.%d %H:%M:%S")
                    dur = int(round(float(row[2])))
                    stage = row[3].strip().lower()
                    if start_dt is None or dt < start_dt:
                        start_dt = dt
                    seg_end = dt + timedelta(seconds=dur)
                    if end_dt is None or seg_end > end_dt:
                        end_dt = seg_end
                    if stage in totals:
                        totals[stage] += dur
            if start_dt is None or end_dt is None:
                continue
            wake_day = end_dt.date()
            if not (start_date <= wake_day <= end_date):
                continue
            span_s = int((end_dt - start_dt).total_seconds())
            by_day_candidates.setdefault(wake_day.isoformat(), []).append({
                "start_dt": start_dt,
                "end_dt": end_dt,
                "span_s": span_s,
                "totals": totals,
            })
        except Exception as exc:
            _warn(f"Failed to parse Health Sync Sleep CSV '{fname}': {type(exc).__name__}: {exc}")
            continue

    merged: dict[str, dict] = {}
    for key, cands in by_day_candidates.items():
        cands.sort(key=lambda c: (-c["span_s"], c["start_dt"]))
        accepted: list[dict] = []
        for cand in cands:
            if all(
                cand["end_dt"] <= acc["start_dt"] or cand["start_dt"] >= acc["end_dt"]
                for acc in accepted
            ):
                accepted.append(cand)
        accepted.sort(key=lambda c: c["start_dt"])
        light_s = sum(c["totals"]["light"] for c in accepted)
        deep_s = sum(c["totals"]["deep"] for c in accepted)
        rem_s = sum(c["totals"]["rem"] for c in accepted)
        awake_s = sum(c["totals"]["awake"] for c in accepted)
        merged[key] = {
            "date": key,
            "source": "csv",
            "start_dt": accepted[0]["start_dt"],
            "end_dt": accepted[-1]["end_dt"],
            "windows": [(c["start_dt"], c["end_dt"]) for c in accepted],
            "span_s": sum(c["span_s"] for c in accepted),
            "actual_s": light_s + deep_s + rem_s,
            "light_s": light_s,
            "deep_s": deep_s,
            "rem_s": rem_s,
            "awake_s": awake_s,
            "segments": len(accepted),
        }
    return merged


def load_health_sync_sleep_windows(
    start_date: date,
    end_date: date,
) -> dict[str, list[tuple[datetime, datetime]]]:
    """
    Load Health Sync Sleep CSVs and map each wake date (YYYY-MM-DD)
    to its chronological list of non-overlapping (start_dt, end_dt) windows.
    """
    details = load_health_sync_sleep_details(start_date, end_date)
    return {k: v["windows"] for k, v in details.items()}


def compute_sleep_hr_metrics(
    d: date,
    hr_by_day: dict[str, dict[int, int]],
    windows_by_day: dict[str, list[tuple[int, int]]],
    sleep_windows: dict[str, list[tuple[datetime, datetime]] | tuple[datetime, datetime]],
) -> tuple[float | None, int | None]:
    """
    Compute (sleep_min10m, avg_sleeping_hr) across the cross-midnight sleep window(s)
    ending on date d. Falls back to 22:30-06:30 if watch was worn overnight
    (>=180 samples in 00:00-07:00) without a Sleep CSV.
    """
    d_str = d.isoformat()
    prev_str = (d - timedelta(days=1)).isoformat()
    prev_wins = windows_by_day.get(prev_str, [])
    day_wins = windows_by_day.get(d_str, [])

    combined: list[tuple[int, int]] = []
    for m, hr in hr_by_day.get(prev_str, {}).items():
        if not in_workout(m, prev_wins):
            combined.append((m - 1440, hr))
    for m, hr in hr_by_day.get(d_str, {}).items():
        if not in_workout(m, day_wins):
            combined.append((m, hr))
    combined.sort()

    if d_str in sleep_windows:
        raw_wins = sleep_windows[d_str]
        win_list = (
            [raw_wins]
            if isinstance(raw_wins, tuple) and len(raw_wins) == 2 and isinstance(raw_wins[0], datetime)
            else list(raw_wins)
        )
        midnight = datetime.combine(d, datetime.min.time())
        offsets = [
            (
                int((s_dt - midnight).total_seconds() // 60),
                int((e_dt - midnight).total_seconds() // 60),
            )
            for s_dt, e_dt in win_list
        ]
        pts = [
            (t, hr)
            for t, hr in combined
            if any(s_off <= t <= e_off for s_off, e_off in offsets)
        ]
        if len(pts) >= 120:
            return compute_quiet_10m(pts), int(round(statistics.mean(hr for _, hr in pts)))

    morning_count = sum(1 for t, _ in combined if 0 <= t <= 420)
    if morning_count >= 180:
        pts = [(t, hr) for t, hr in combined if -90 <= t <= 390]
        if len(pts) >= 120:
            return compute_quiet_10m(pts), int(round(statistics.mean(hr for _, hr in pts)))

    return None, None


def compute_day_metrics(
    start_date: date,
    end_date: date,
    hr_by_day: dict[str, dict[int, int]],
    windows_by_day: dict[str, list[tuple[int, int]]],
    wellness_by_day: dict[str, dict],
    sleep_windows: dict[str, list[tuple[datetime, datetime]] | tuple[datetime, datetime]] | None = None,
) -> dict[str, dict]:
    """Compute unified daily HR floor, sleep HR, workday load, steps, and weight metrics."""
    days: dict[str, dict] = {}
    sleep_map = sleep_windows or {}
    cur = start_date
    while cur <= end_date:
        d_str = cur.isoformat()
        day_pts_map = hr_by_day.get(d_str, {})
        day_wins = windows_by_day.get(d_str, [])
        non_wo = sorted(
            (m, hr) for m, hr in day_pts_map.items() if not in_workout(m, day_wins)
        )
        sleep_min10m, avg_sleeping_hr = compute_sleep_hr_metrics(cur, hr_by_day, windows_by_day, sleep_map)
        if sleep_min10m is not None:
            min10m = sleep_min10m
            rhr_source = "sleep"
        else:
            min10m = compute_quiet_10m(non_wo)
            rhr_source = "waking" if min10m is not None else None
        work_pts = [hr for m, hr in non_wo if 8 * 60 <= m <= 17 * 60]
        w_row = wellness_by_day.get(d_str, {})
        wt_kg = w_row.get("weight")
        days[d_str] = {
            "date": d_str,
            "total_samples": len(day_pts_map),
            "non_workout_samples": len(non_wo),
            "min10m": round(min10m, 1) if min10m is not None else None,
            "rhr_int": int(round(min10m)) if min10m is not None else None,
            "rhr_source": rhr_source,
            "avg_sleeping_hr": avg_sleeping_hr,
            "avgSleepingHR_existing": w_row.get("avgSleepingHR"),
            "work_samples": len(work_pts),
            "work_avg_hr": round(statistics.mean(work_pts), 1) if work_pts else None,
            "work_min_100": sum(1 for hr in work_pts if hr >= 100) if work_pts else None,
            "work_min_115": sum(1 for hr in work_pts if hr >= 115) if work_pts else None,
            "steps": w_row.get("steps"),
            "restingHR_existing": w_row.get("restingHR"),
            "weight_lbs": round(wt_kg * 2.20462, 1) if wt_kg else None,
        }
        cur += timedelta(days=1)
    return days


def percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * pct
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac


def cmd_sync_rhr(args: argparse.Namespace) -> int:
    athlete_id, api_key = load_intervals_creds()
    today = date.today()
    today_str = today.isoformat()
    start_date = today - timedelta(days=args.days)

    hr_by_day = load_health_sync_hr(start_date - timedelta(days=1), today)
    sleep_details = load_health_sync_sleep_details(start_date, today)
    sleep_windows = {k: v["windows"] for k, v in sleep_details.items()}
    acts = intervals_request(
        "GET",
        f"/athlete/{athlete_id}/activities?oldest={(start_date - timedelta(days=1)).isoformat()}&newest={today_str}",
        api_key,
    ) or []
    well_rows = intervals_request(
        "GET",
        f"/athlete/{athlete_id}/wellness?oldest={start_date.isoformat()}&newest={today_str}",
        api_key,
    ) or []

    windows = build_workout_windows(acts)
    wellness_by_day = {r["id"]: r for r in well_rows if r.get("id")}
    day_metrics = compute_day_metrics(
        start_date, today, hr_by_day, windows, wellness_by_day, sleep_windows
    )

    synced: list[tuple[str, dict, dict]] = []
    failed_days: list[tuple[str, str]] = []
    skipped_existing = 0
    skipped_sparse = 0

    all_sync_days = sorted(set(day_metrics.keys()) | set(sleep_details.keys()))
    for d_str in all_sync_days:
        dm = day_metrics.get(d_str)
        payload: dict[str, int] = {}
        is_today = d_str == today_str
        # Today syncs overnight sleeping RHR immediately without locking partial daytime waking HR;
        # completed past days sync either sleeping RHR or full-day (>=180 samples) waking RHR.
        has_valid_rhr = bool(
            dm
            and dm["rhr_int"] is not None
            and (
                dm["rhr_source"] == "sleep"
                or ((not is_today) and dm["non_workout_samples"] >= 180)
            )
        )
        if dm and has_valid_rhr:
            if dm["restingHR_existing"] is None or args.force:
                payload["restingHR"] = dm["rhr_int"]
            if dm["avg_sleeping_hr"] is not None and (
                dm["avgSleepingHR_existing"] is None or args.force
            ):
                payload["avgSleepingHR"] = dm["avg_sleeping_hr"]
        elif dm is not None and not is_today:
            skipped_sparse += 1

        sd = sleep_details.get(d_str)
        if sd:
            existing_sleep = (wellness_by_day.get(d_str, {}).get("sleepSecs") or 0)
            if sd["actual_s"] > existing_sleep + 300:
                payload["sleepSecs"] = sd["actual_s"]
                payload["LightSleep"] = sd["light_s"]
                payload["DeepSleep"] = sd["deep_s"]
                payload["REMSleep"] = sd["rem_s"]

        if not payload:
            if dm and has_valid_rhr:
                skipped_existing += 1
            continue
        if not args.dry_run:
            try:
                intervals_request(
                    "PUT",
                    f"/athlete/{athlete_id}/wellness/{d_str}",
                    api_key,
                    payload=payload,
                )
            except Exception as exc:
                err_msg = f"{type(exc).__name__}: {exc}"
                failed_days.append((d_str, err_msg))
                _warn(f"Failed to sync Intervals.icu wellness for {d_str}: {err_msg}")
                continue
        synced.append((d_str, payload, dm or {"weight_lbs": None, "steps": None}))

    if synced:
        rhrs = [x[1]["restingHR"] for x in synced if "restingHR" in x[1]]
        sleep_avgs = [x[1]["avgSleepingHR"] for x in synced if "avgSleepingHR" in x[1]]
        sleep_healed = [f"{x[0]}={x[1]['sleepSecs']}s" for x in synced if "sleepSecs" in x[1]]
        parts = []
        if rhrs:
            parts.append(
                f"restingHR min={min(rhrs)}, median={int(round(statistics.median(rhrs)))}, max={max(rhrs)} bpm"
            )
        if sleep_avgs:
            parts.append(
                f"avgSleepingHR={','.join(str(v) for v in sleep_avgs)} bpm"
            )
        if sleep_healed:
            parts.append(f"sleepMerged={','.join(sleep_healed)}")
        print(
            f"Synced {len(synced)} day(s) ({synced[0][0]} -> {synced[-1][0]}): "
            + "; ".join(parts)
            + (" [DRY-RUN]" if args.dry_run else "")
        )
        # Verify an existing wellness row that had weight/steps kept intact
        check_candidates = [x for x in synced if x[2]["weight_lbs"] or x[2]["steps"]]
        if check_candidates and not args.dry_run:
            sample_day = check_candidates[-1][0]
            try:
                after_rows = intervals_request(
                    "GET",
                    f"/athlete/{athlete_id}/wellness?oldest={sample_day}&newest={sample_day}",
                    api_key,
                ) or []
                if after_rows:
                    ar = after_rows[0]
                    print(
                        f"Verified intact merge on {sample_day}: restingHR={ar.get('restingHR')}, "
                        f"avgSleepingHR={ar.get('avgSleepingHR')}, steps={ar.get('steps')}, weight={ar.get('weight')}"
                    )
            except Exception as exc:
                _warn(f"Post-sync verification GET failed on {sample_day}: {type(exc).__name__}: {exc}")
    else:
        print("Synced 0 new days.")
    print(f"Skipped: existing={skipped_existing}, sparse(<180 samples)={skipped_sparse}")
    if failed_days:
        summary = ", ".join(f"{d} ({err})" for d, err in failed_days)
        print(f"Failed {len(failed_days)} day(s): {summary}", file=sys.stderr)
        return 1
    return 0


def parse_strength_meta(desc: str) -> dict:
    sets_m = re.search(r"(\d+)\s+sets\b", desc or "", re.I)
    vol_m = re.search(r"([\d,]+)\s+lb\b", desc or "", re.I)
    prs = re.findall(r"★\s*([^\n]+)", desc or "")
    if not prs and re.search(r"\b(\d+)\s+PRs?\b", desc or "", re.I):
        prs = re.findall(r"([^\n•|]+?\bPR\b[^\n•|]*)", desc or "", re.I)
    return {
        "sets": int(sets_m.group(1)) if sets_m else None,
        "volume_lb": int(vol_m.group(1).replace(",", "")) if vol_m else None,
        "prs": [p.strip() for p in prs],
    }


def summarize_activity(act: dict) -> dict:
    atype = act.get("type") or ""
    dur_min = round((act.get("moving_time") or act.get("elapsed_time") or 0) / 60.0, 1)
    desc = act.get("description") or ""
    zones = act.get("icu_hr_zone_times") or []
    z5_7_sec = sum(zones[4:7]) if len(zones) >= 7 else 0
    base = {
        "id": act.get("id"),
        "date": (act.get("start_date_local") or "")[:10],
        "start_local": act.get("start_date_local"),
        "name": act.get("name"),
        "type": atype,
        "duration_min": dur_min,
        "avg_hr": act.get("average_heartrate"),
        "max_hr": act.get("max_heartrate"),
        "rpe": act.get("icu_rpe"),
        "avg_watts": act.get("icu_average_watts"),
        "np_watts": act.get("icu_weighted_avg_watts"),
        "training_load": act.get("icu_training_load"),
        "z5_7_min": round(z5_7_sec / 60.0, 1),
        "description": desc,
    }
    if atype == "WeightTraining":
        base["strength"] = parse_strength_meta(desc)
    return base


def build_report_data(days: int, baseline_days: int) -> dict:
    athlete_id, api_key = load_intervals_creds()
    today = date.today()
    yesterday = today - timedelta(days=1)
    win_start = today - timedelta(days=days)
    base_end = win_start - timedelta(days=1)
    base_start = win_start - timedelta(days=baseline_days)

    hr_by_day = load_health_sync_hr(base_start - timedelta(days=1), yesterday)
    sleep_windows = load_health_sync_sleep_windows(base_start, yesterday)
    acts = intervals_request(
        "GET",
        f"/athlete/{athlete_id}/activities?oldest={(base_start - timedelta(days=1)).isoformat()}&newest={(today + timedelta(days=1)).isoformat()}",
        api_key,
    ) or []
    well_rows = intervals_request(
        "GET",
        f"/athlete/{athlete_id}/wellness?oldest={base_start.isoformat()}&newest={today.isoformat()}",
        api_key,
    ) or []

    windows = build_workout_windows(acts)
    wellness_by_day = {r["id"]: r for r in well_rows if r.get("id")}
    all_days = compute_day_metrics(
        base_start, yesterday, hr_by_day, windows, wellness_by_day, sleep_windows
    )

    base_rows = [all_days[d] for d in sorted(all_days) if base_start.isoformat() <= d <= base_end.isoformat()]
    win_rows = [all_days[d] for d in sorted(all_days) if win_start.isoformat() <= d <= yesterday.isoformat()]

    def stats_for(rows: list[dict], key: str) -> dict:
        vals = sorted(float(r[key]) for r in rows if r.get(key) is not None)
        if not vals:
            return {"count": 0, "mean": None, "p95": None, "min": None, "max": None}
        return {
            "count": len(vals),
            "mean": round(statistics.mean(vals), 1),
            "p95": round(percentile(vals, 0.95), 1),
            "min": round(vals[0], 1),
            "max": round(vals[-1], 1),
        }

    base_stats = {
        "min10m": stats_for(base_rows, "min10m"),
        "steps": stats_for(base_rows, "steps"),
        "work_avg_hr": stats_for(base_rows, "work_avg_hr"),
        "work_min_100": stats_for(base_rows, "work_min_100"),
    }

    # Composite physical workday score normalized against 30d baseline means
    b_steps_mean = base_stats["steps"]["mean"] or 10000.0
    b_min100_mean = max(base_stats["work_min_100"]["mean"] or 20.0, 10.0)

    def add_work_score(rows: list[dict]) -> None:
        for r in rows:
            if r.get("steps") is not None and r.get("work_min_100") is not None:
                score = 0.5 * (r["steps"] / b_steps_mean) + 0.5 * (r["work_min_100"] / b_min100_mean)
                r["workday_score"] = round(score, 2)
            else:
                r["workday_score"] = None

    add_work_score(base_rows)
    add_work_score(win_rows)
    base_stats["workday_score"] = stats_for(base_rows, "workday_score")

    win_acts = [
        summarize_activity(a)
        for a in acts
        if win_start.isoformat() <= (a.get("start_date_local") or "")[:10] <= today.isoformat()
    ]
    win_acts.sort(key=lambda a: a["start_local"] or "")

    base_acts = [
        summarize_activity(a)
        for a in acts
        if base_start.isoformat() <= (a.get("start_date_local") or "")[:10] <= base_end.isoformat()
    ]

    # Weight trend (include today's weigh-in if present)
    wt_vals = [
        (d, round(wellness_by_day[d]["weight"] * 2.20462, 1))
        for d in sorted(wellness_by_day)
        if wellness_by_day[d].get("weight")
    ]
    latest_wt = wt_vals[-1] if wt_vals else None
    win_wts = [w for d, w in wt_vals if d >= win_start.isoformat()]
    base_wts = [w for d, w in wt_vals if d < win_start.isoformat()]

    # Deterministic milestone callouts
    callouts: list[str] = []
    scored_win = [r for r in win_rows if r.get("workday_score") is not None]
    if scored_win and base_stats["workday_score"]["p95"] is not None:
        top_day = max(scored_win, key=lambda r: r["workday_score"])
        if top_day["workday_score"] >= base_stats["workday_score"]["p95"]:
            callouts.append(
                f"Top 5% physical workday on {top_day['date']}: {top_day['steps']:,} steps + "
                f"{top_day['work_min_100']} min ≥100 bpm (work avg {top_day['work_avg_hr']} bpm)"
            )

    steps_win = [r for r in win_rows if r.get("steps") is not None]
    if steps_win and base_stats["steps"]["max"] is not None:
        mx_st = max(steps_win, key=lambda r: r["steps"])
        if mx_st["steps"] > base_stats["steps"]["max"]:
            callouts.append(
                f"New 30-day max steps on {mx_st['date']}: {mx_st['steps']:,} steps (prior max {int(base_stats['steps']['max']):,})"
            )

    # Check cardio PRs vs baseline
    base_z5_np = max((a["np_watts"] or 0 for a in base_acts if a["type"] == "VirtualRide"), default=0)
    base_max_hr = max((a["max_hr"] or 0 for a in base_acts), default=0)
    for a in win_acts:
        if a["type"] == "VirtualRide" and (a["np_watts"] or 0) > base_z5_np and base_z5_np > 0:
            callouts.append(
                f"New 30-day peak Ride NP on {a['date']}: {a['np_watts']} W ({a['name']})"
            )
            base_z5_np = a["np_watts"]
        if (a["max_hr"] or 0) > base_max_hr and base_max_hr > 0:
            callouts.append(
                f"New 30-day peak HR on {a['date']}: {a['max_hr']} bpm ({a['name']})"
            )
            base_max_hr = a["max_hr"]
        if a.get("strength") and a["strength"]["prs"]:
            callouts.append(f"Strength PR on {a['date']} ({a['name']}): {', '.join(a['strength']['prs'])}")

    # Quiet HR floor shift check
    rhr_win_vals = [r["min10m"] for r in win_rows if r.get("min10m") is not None]
    if rhr_win_vals and base_stats["min10m"]["mean"] is not None:
        win_rhr_mean = round(statistics.mean(rhr_win_vals), 1)
        delta_rhr = round(win_rhr_mean - base_stats["min10m"]["mean"], 1)
        if delta_rhr >= 4.0:
            callouts.append(
                f"Quiet HR floor elevated (+{delta_rhr} bpm vs 30d baseline: {win_rhr_mean} vs {base_stats['min10m']['mean']} bpm)"
            )
        elif delta_rhr <= -3.0:
            callouts.append(
                f"Quiet HR floor trending down ({delta_rhr} bpm vs 30d baseline: {win_rhr_mean} vs {base_stats['min10m']['mean']} bpm)"
            )

    return {
        "window": {"start": win_start.isoformat(), "end": today.isoformat(), "days": days},
        "baseline": {"start": base_start.isoformat(), "end": base_end.isoformat(), "days": baseline_days, "stats": base_stats},
        "weight": {
            "latest": {"date": latest_wt[0], "lbs": latest_wt[1]} if latest_wt else None,
            "win_avg_lbs": round(statistics.mean(win_wts), 1) if win_wts else None,
            "base_avg_lbs": round(statistics.mean(base_wts), 1) if base_wts else None,
        },
        "callouts": callouts,
        "daily_workday": win_rows,
        "activities": win_acts,
    }


def format_report_markdown(rep: dict) -> str:
    w = rep["window"]
    b = rep["baseline"]
    bs = b["stats"]
    lines = [
        f"# Armory Fit Weekly Data Snapshot ({w['start']} -> {w['end']})",
        f"*Baseline window: {b['start']} -> {b['end']} ({b['days']}d)*",
        "",
        "## Milestones & Callouts",
    ]
    if rep["callouts"]:
        for c in rep["callouts"]:
            lines.append(f"- **{c}**")
    else:
        lines.append("- Steady week inside normal 30-day ranges.")

    lines.extend([
        "",
        "## 30-Day Baseline vs. Last 7 Days",
        f"- **Quiet 10-min HR floor (`Min10m`):** 30d avg `{bs['min10m']['mean']} bpm` (range `{bs['min10m']['min']}–{bs['min10m']['max']}`)",
        f"- **Daily Steps:** 30d avg `{int(round(bs['steps']['mean'])):,}` (30d p95 `{int(round(bs['steps']['p95'])):,}`, max `{int(bs['steps']['max']):,}`)" if bs["steps"]["mean"] else "- **Daily Steps:** n/a",
        f"- **Workday Strain (8a–5p non-workout):** avg `{bs['work_avg_hr']['mean']} bpm`, `{bs['work_min_100']['mean']} min/day` ≥100 bpm (30d p95 `{bs['work_min_100']['p95']} min`)",
    ])
    wt = rep["weight"]
    if wt["latest"]:
        lines.append(
            f"- **Weight:** latest `{wt['latest']['lbs']} lb` ({wt['latest']['date']}) | 7d avg `{wt['win_avg_lbs']} lb` vs 30d avg `{wt['base_avg_lbs']} lb`"
        )

    lines.extend([
        "",
        "## Daily Workday & HR Floor (Non-Workout)",
        "| Date | Quiet 10m | Work Avg (8–5) | ≥100 bpm | Steps | Score | Weight |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ])
    for r in rep["daily_workday"]:
        q = f"{r['min10m']}" if r["min10m"] is not None else "-"
        wa = f"{r['work_avg_hr']}" if r["work_avg_hr"] is not None else "-"
        m100 = f"{r['work_min_100']}m" if r["work_min_100"] is not None else "-"
        st = f"{r['steps']:,}" if r["steps"] is not None else "-"
        sc = f"{r['workday_score']:.2f}" if r.get("workday_score") is not None else "-"
        wt_s = f"{r['weight_lbs']}" if r["weight_lbs"] is not None else "-"
        lines.append(f"| {r['date']} | {q} | {wa} | {m100} | {st} | {sc} | {wt_s} |")

    lines.extend(["", "## Workouts (Last 7 Days)"])
    if not rep["activities"]:
        lines.append("- No recorded workouts in window.")
    for a in rep["activities"]:
        if a["type"] == "WeightTraining":
            st = a.get("strength", {})
            parts = [f"{a['duration_min']:.0f}m"]
            if st.get("sets"):
                parts.append(f"{st['sets']} sets")
            if st.get("volume_lb"):
                parts.append(f"{st['volume_lb']:,} lb")
            if a.get("rpe"):
                parts.append(f"RPE {a['rpe']}/10")
            if st.get("prs"):
                parts.append("PR: " + ", ".join(st["prs"]))
            lines.append(f"- **{a['date']} · {a['name']}** (`WeightTraining`): {' · '.join(parts)}")
        else:
            parts = [f"{a['duration_min']:.0f}m"]
            if a.get("avg_watts"):
                parts.append(f"{a['avg_watts']}W avg / {a.get('np_watts') or '-'}W NP")
            if a.get("avg_hr"):
                parts.append(f"HR {a['avg_hr']}/{a.get('max_hr') or '-'} bpm")
            if a.get("z5_7_min"):
                parts.append(f"Z5–Z7 {a['z5_7_min']}m")
            if a.get("rpe"):
                parts.append(f"RPE {a['rpe']}/10")
            lines.append(f"- **{a['date']} · {a['name']}** (`{a['type']}`): {' · '.join(parts)}")
            if a.get("description"):
                lines.append(f"  - _{a['description']}_")

    return "\n".join(lines)


def cmd_report(args: argparse.Namespace) -> int:
    rep = build_report_data(args.days, args.baseline_days)
    if args.json:
        print(json.dumps(rep, indent=2))
    else:
        print(format_report_markdown(rep))
    return 0


def format_inline_md(text: str) -> str:
    esc = html.escape(text, quote=False)
    esc = re.sub(r"`([^`]+)`", r'<code style="background:#f1f5f9;padding:1px 5px;border-radius:4px;font-size:13px;color:#0f172a;">\1</code>', esc)
    esc = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", esc)
    esc = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", esc)
    return esc


def markdown_to_html(md_text: str, title: str, conv_id: str | None, conv_title: str | None) -> str:
    lines = md_text.splitlines()
    blocks: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        if not line.strip():
            i += 1
            continue
        # Headings
        if line.startswith("# "):
            blocks.append(f'<h2 style="margin:20px 0 10px;font-size:20px;color:#0f172a;">{format_inline_md(line[2:].strip())}</h2>')
            i += 1
            continue
        if line.startswith("## "):
            blocks.append(f'<h3 style="margin:22px 0 8px;font-size:16px;color:#0f172a;border-bottom:1px solid #e2e8f0;padding-bottom:4px;">{format_inline_md(line[3:].strip())}</h3>')
            i += 1
            continue
        if line.startswith("### "):
            blocks.append(f'<h4 style="margin:14px 0 6px;font-size:14px;color:#334155;">{format_inline_md(line[4:].strip())}</h4>')
            i += 1
            continue
        # Table
        if line.strip().startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|[\s:\-|]+\|\s*$", lines[i + 1]):
            headers = [c.strip() for c in line.strip().strip("|").split("|")]
            i += 2
            rows_html = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cols = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                tds = "".join(
                    f'<td style="padding:7px 8px;border-bottom:1px solid #e2e8f0;font-size:13px;color:#1e293b;">{format_inline_md(c)}</td>'
                    for c in cols
                )
                rows_html.append(f"<tr>{tds}</tr>")
                i += 1
            ths = "".join(
                f'<th style="padding:8px;text-align:left;background:#f8fafc;border-bottom:2px solid #cbd5e1;font-size:12px;color:#475569;text-transform:uppercase;">{format_inline_md(h)}</th>'
                for h in headers
            )
            blocks.append(
                f'<div style="overflow-x:auto;margin:10px 0 16px;"><table style="width:100%;border-collapse:collapse;">'
                f"<thead><tr>{ths}</tr></thead><tbody>{''.join(rows_html)}</tbody></table></div>"
            )
            continue
        # Bullet list
        if re.match(r"^\s*[-*]\s+", line):
            items = []
            while i < len(lines) and re.match(r"^\s*[-*]\s+", lines[i]):
                item_txt = re.sub(r"^\s*[-*]\s+", "", lines[i].rstrip())
                items.append(f'<li style="margin:5px 0;line-height:1.5;">{format_inline_md(item_txt)}</li>')
                i += 1
            blocks.append(f'<ul style="margin:6px 0 14px;padding-left:20px;color:#1e293b;">{"".join(items)}</ul>')
            continue
        # Paragraph
        para = [line]
        i += 1
        while i < len(lines) and lines[i].strip() and not lines[i].startswith(("#", "|")) and not re.match(r"^\s*[-*]\s+", lines[i]):
            para.append(lines[i].rstrip())
            i += 1
        blocks.append(f'<p style="margin:8px 0 12px;line-height:1.55;color:#1e293b;">{format_inline_md(" ".join(para))}</p>')

    chat_label = html.escape(conv_title or title)
    conv_block = ""
    if conv_id:
        conv_href = f"conversation://{html.escape(conv_id)}"
        conv_block = (
            f'<div style="margin-top:14px;padding:14px 16px;background:#f8fafc;border:1px solid #cbd5e1;border-radius:8px;">'
            f'<div style="font-weight:700;color:#0f172a;font-size:14px;margin-bottom:4px;">Have questions? Jump into this Antigravity chat</div>'
            f'<div style="font-size:13px;color:#334155;line-height:1.5;">Open Antigravity on your OptiPlex and click <strong>{chat_label}</strong> at the top of your sidebar '
            f'(<a href="{conv_href}" style="color:#2563eb;text-decoration:none;"><code>{conv_href}</code></a>) — all this week\'s numbers are already loaded there.</div>'
            f"</div>"
        )
    else:
        conv_block = (
            f'<div style="margin-top:14px;padding:14px 16px;background:#f8fafc;border:1px solid #cbd5e1;border-radius:8px;">'
            f'<div style="font-weight:700;color:#0f172a;font-size:14px;margin-bottom:4px;">Have questions? Jump into this Antigravity chat</div>'
            f'<div style="font-size:13px;color:#334155;">Open Antigravity and look for <strong>{chat_label}</strong> at the top of your sidebar.</div>'
            f"</div>"
        )

    return f"""<!DOCTYPE html>
<html>
<body style="margin:0;padding:16px;background:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;font-size:15px;color:#0f172a;">
  <div style="max-width:660px;margin:0 auto;background:#ffffff;border-radius:12px;overflow:hidden;border:1px solid #e2e8f0;">
    <div style="background:#0f172a;color:#ffffff;padding:18px 22px;">
      <div style="font-size:11px;letter-spacing:0.08em;text-transform:uppercase;color:#94a3b8;">Armory Fit · Sunday Coaching Brief</div>
      <div style="font-size:20px;font-weight:700;margin-top:4px;">{html.escape(title)}</div>
    </div>
    <div style="padding:18px 22px;">
      {"".join(blocks)}
      <div style="margin-top:22px;padding-top:16px;border-top:1px solid #e2e8f0;">
        <a href="https://intervals.icu" style="display:inline-block;background:#2563eb;color:#ffffff;text-decoration:none;font-weight:600;font-size:14px;padding:10px 16px;border-radius:8px;">Open Intervals.icu</a>
        {conv_block}
      </div>
    </div>
  </div>
</body>
</html>"""


def load_email_config() -> dict:
    for p in EMAIL_CONFIG_CANDIDATES:
        if p.exists():
            with p.open("r", encoding="utf-8") as f:
                return json.load(f)
    raise FileNotFoundError("Gmail SMTP config (email_config.json) not found.")


def send_gmail_html(subject: str, text_body: str, html_body: str) -> None:
    cfg = load_email_config()
    gmail = cfg["gmail"]
    user = gmail["email"]
    pwd = gmail["app_password"]

    msg = MIMEMultipart("alternative")
    msg["From"] = f"Armory Fit Coach <{user}>"
    msg["To"] = RECIPIENT_EMAIL
    msg["Subject"] = subject
    msg.attach(MIMEText(text_body, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    with smtplib.SMTP("smtp.gmail.com", 587, timeout=15) as server:
        server.starttls()
        server.login(user, pwd)
        server.sendmail(user, [RECIPIENT_EMAIL], msg.as_string())


def send_ntfy_push(title: str, body: str) -> None:
    url = f"https://ntfy.sh/{NTFY_TOPIC}"
    headers = {
        "Title": title,
        "Priority": "default",
        "Tags": "bar_chart,muscle",
        "Click": "https://mail.google.com/mail/u/0/#search/Weekly+Armory",
    }
    req = urllib.request.Request(url, data=body.encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=12) as resp:
        if resp.status != 200:
            raise RuntimeError(f"ntfy returned HTTP {resp.status}")


def cmd_deliver(args: argparse.Namespace) -> int:
    md_text = Path(args.body_file).read_text(encoding="utf-8")
    html_body = markdown_to_html(md_text, args.subject, args.conv_id, args.conv_title)
    plain_footer = "\n\n---\nOpen Intervals.icu: https://intervals.icu\n"
    if args.conv_title or args.conv_id:
        plain_footer += f"Antigravity Chat: {args.conv_title or args.subject}"
        if args.conv_id:
            plain_footer += f" (conversation://{args.conv_id})"
        plain_footer += "\n"
    full_text = md_text + plain_footer

    if args.dry_run:
        print(f"[DRY-RUN] Subject: {args.subject}")
        print(f"[DRY-RUN] Recipient: {RECIPIENT_EMAIL}")
        print(f"[DRY-RUN] HTML bytes: {len(html_body.encode('utf-8'))}")
        print(f"[DRY-RUN] ntfy Title: {args.ntfy_title}")
        print(f"[DRY-RUN] ntfy Body: {args.ntfy_body}")
        return 0

    send_gmail_html(args.subject, full_text, html_body)
    print(f"[+] Sent HTML brief email to {RECIPIENT_EMAIL}")
    send_ntfy_push(args.ntfy_title, args.ntfy_body)
    print(f"[+] Sent ntfy push to topic '{NTFY_TOPIC}'")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Weekly Armory Fit S&C & Workday Brief CLI")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--sync-rhr", action="store_true", help="Sync daily quiet 10-min restingHR to Intervals.icu")
    group.add_argument("--report", action="store_true", help="Compute 7-day vs 30-day workout + workday report")
    group.add_argument("--deliver", action="store_true", help="Send formatted brief via Gmail + ntfy")

    parser.add_argument("--days", type=int, default=35, help="Lookback days (--sync-rhr default 35, --report default 7)")
    parser.add_argument("--baseline-days", type=int, default=30, help="Baseline days prior to report window")
    parser.add_argument("--force", action="store_true", help="Overwrite existing restingHR values in Intervals.icu")
    parser.add_argument("--json", action="store_true", help="Emit JSON for --report")
    parser.add_argument("--dry-run", action="store_true", help="Preview without mutating Intervals.icu or sending messages")

    parser.add_argument("--subject", default="", help="Email subject for --deliver")
    parser.add_argument("--ntfy-title", default="Weekly Armory Brief", help="ntfy title for --deliver")
    parser.add_argument("--ntfy-body", default="", help="ntfy body for --deliver")
    parser.add_argument("--body-file", default="", help="Markdown file path for --deliver")
    parser.add_argument("--conv-id", default="", help="Antigravity conversation ID for follow-up jump card")
    parser.add_argument("--conv-title", default="", help="Antigravity conversation title for follow-up jump card")

    # Adjust default --days when --report is selected without explicit --days
    if "--report" in sys.argv and "--days" not in sys.argv:
        parser.set_defaults(days=7)

    args = parser.parse_args()
    if args.sync_rhr:
        return cmd_sync_rhr(args)
    if args.report:
        return cmd_report(args)
    if args.deliver:
        if not args.subject or not args.body_file or not args.ntfy_body:
            parser.error("--deliver requires --subject, --ntfy-body, and --body-file")
        return cmd_deliver(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
