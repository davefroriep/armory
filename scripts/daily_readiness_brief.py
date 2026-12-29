#!/usr/bin/env python3
"""
Daily Armory Fit Readiness Glance (Mobile HTML Email + 1-line ntfy).

Pulls Intervals.icu wellness & workouts, Health Sync 1-min HR CSVs, and
Health Sync Sleep CSVs to send a fast, zero-clutter 3-second mobile check-in.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import html
import json
import logging
import logging.handlers
import os
from pathlib import Path
import re
import smtplib
import statistics
import sys
import time
import urllib.error
import urllib.request

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import weekly_sc_brief as wsb

BRIEF_LOG_PATH = Path(r"S:\ArmoryCam\logs\daily_readiness_brief.log")


def _configure_brief_log() -> logging.Logger:
    logger = logging.getLogger("daily_readiness_brief")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    try:
        BRIEF_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(
            BRIEF_LOG_PATH, maxBytes=2 * 1024 * 1024, backupCount=2, encoding="utf-8"
        )
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        logger.addHandler(fh)
    except OSError:
        pass
    return logger


def _send_brief_error_ntfy(err_text: str) -> None:
    try:
        url = f"https://ntfy.sh/{wsb.NTFY_TOPIC}"
        req = urllib.request.Request(
            url,
            data=f"Daily Readiness Brief failed:\n{err_text[:400]}".encode("utf-8"),
            headers={
                "Title": "Armory Daily Readiness Brief Failed",
                "Priority": "high",
                "Tags": "warning,heart",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
    except Exception:
        pass


def fmt_hm(seconds: int | float | None) -> str:
    if seconds is None:
        return "—"
    s = int(round(seconds))
    h, rem = divmod(s, 3600)
    m = rem // 60
    return f"{h}h {m:02d}m" if h else f"{m}m"


def short_workout_name(act: dict) -> str:
    """Compact human label for Yesterday's workout row."""
    name = (act.get("name") or "").strip()
    atype = act.get("type") or ""
    nl = name.lower()
    if atype == "WeightTraining":
        clean = re.sub(r"\s*\(finish\)\s*", "", name, flags=re.I).strip()
        return clean or "Lift"
    if "airbike" in nl or "billat" in nl or "4×4" in name or "4x4" in nl or "5×3" in name or "z5" in nl:
        return "AirBike Z5"
    if "spin" in nl or "z2" in nl:
        return "Spin Z2"
    if "galloway" in nl or "treadmill" in nl:
        return "Galloway"
    if "ruck" in nl:
        return "Ruck"
    return name[:18] or "Workout"


def has_today_sleep(today: date) -> bool:
    """Quick check whether today's sleep is present in Sleep CSVs or Intervals.icu."""
    d_str = today.isoformat()
    if wsb.load_health_sync_sleep_details(today, today).get(d_str):
        return True
    try:
        athlete_id, api_key = wsb.load_intervals_creds()
    except (FileNotFoundError, KeyError, json.JSONDecodeError, OSError) as exc:
        print(
            f"[ERROR] Intervals.icu credentials error while checking sleep for {d_str}: "
            f"{type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return False
    try:
        row = wsb.intervals_request(
            "GET",
            f"/athlete/{athlete_id}/wellness/{d_str}",
            api_key,
        )
        if isinstance(row, dict) and row.get("sleepSecs"):
            return True
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            # Wellness row not created yet -> genuinely not synced yet.
            return False
        if exc.code in (401, 403):
            print(
                f"[ERROR] Intervals.icu auth error (HTTP {exc.code}) checking sleep for {d_str}: {exc}",
                file=sys.stderr,
            )
        else:
            print(
                f"[WARN] Intervals.icu API error (HTTP {exc.code}) checking sleep for {d_str}: {exc}",
                file=sys.stderr,
            )
    except Exception as exc:
        print(
            f"[WARN] Intervals.icu sleep check failed for {d_str} ({type(exc).__name__}): {exc}",
            file=sys.stderr,
        )
    return False


def wait_for_sleep(
    today: date,
    wait_mins: int = 0,
    wait_until: str = "",
    poll_mins: int = 15,
) -> None:
    if wait_until:
        hh, mm = (int(x) for x in wait_until.split(":", 1))
        deadline = (
            datetime.combine(today, datetime.min.time())
            .replace(hour=hh, minute=mm)
            .timestamp()
        )
    elif wait_mins > 0:
        deadline = time.time() + wait_mins * 60
    else:
        return

    if time.time() >= deadline or has_today_sleep(today):
        return

    poll_secs = max(60, int(poll_mins) * 60)
    until_lbl = datetime.fromtimestamp(deadline).strftime("%H:%M")
    print(
        f"Today's sleep ({today.isoformat()}) not synced yet; checking every {poll_mins}m until {until_lbl}..."
    )
    while time.time() < deadline:
        sleep_s = min(poll_secs, max(5, int(deadline - time.time())))
        time.sleep(sleep_s)
        if has_today_sleep(today):
            if not wsb.load_health_sync_sleep_details(today, today).get(today.isoformat()):
                time.sleep(30)
            print(f"Sleep detected for {today.isoformat()}!")
            return
    print("Sleep wait window elapsed; proceeding with latest available data.")


def collect_brief_context(ref_date: date) -> dict:
    athlete_id, api_key = wsb.load_intervals_creds()
    yesterday = ref_date - timedelta(days=1)
    base_start = ref_date - timedelta(days=34)

    hr_by_day = wsb.load_health_sync_hr(base_start - timedelta(days=1), ref_date)
    sleep_details_csv = wsb.load_health_sync_sleep_details(base_start, ref_date)
    sleep_windows = {k: v["windows"] for k, v in sleep_details_csv.items()}

    acts = wsb.intervals_request(
        "GET",
        f"/athlete/{athlete_id}/activities?oldest={(base_start - timedelta(days=1)).isoformat()}&newest={(ref_date + timedelta(days=1)).isoformat()}",
        api_key,
    ) or []
    well_rows = wsb.intervals_request(
        "GET",
        f"/athlete/{athlete_id}/wellness?oldest={base_start.isoformat()}&newest={ref_date.isoformat()}",
        api_key,
    ) or []

    windows = wsb.build_workout_windows(acts)
    wellness_by_day = {r["id"]: r for r in well_rows if r.get("id")}
    all_days = wsb.compute_day_metrics(
        base_start, ref_date, hr_by_day, windows, wellness_by_day, sleep_windows
    )

    prior_days = [all_days[d] for d in sorted(all_days) if d < yesterday.isoformat()]
    steps_vals = [float(r["steps"]) for r in prior_days if r.get("steps") is not None]
    min100_vals = [float(r["work_min_100"]) for r in prior_days if r.get("work_min_100") is not None]
    b_steps_mean = statistics.mean(steps_vals) if steps_vals else 10000.0
    b_min100_mean = max(statistics.mean(min100_vals) if min100_vals else 20.0, 10.0)

    acts_by_day: dict[str, list[dict]] = {}
    for a in acts:
        s = wsb.summarize_activity(a)
        acts_by_day.setdefault(s["date"], []).append(s)
    for d in acts_by_day:
        acts_by_day[d].sort(key=lambda x: x.get("start_local") or "")

    for d_str, r in all_days.items():
        w = wellness_by_day.get(d_str, {})
        if r.get("steps") is not None and r.get("work_min_100") is not None:
            r["workday_score"] = round(
                0.5 * (r["steps"] / b_steps_mean) + 0.5 * (r["work_min_100"] / b_min100_mean),
                2,
            )
        elif r.get("steps") is not None:
            r["workday_score"] = round(r["steps"] / b_steps_mean, 2)
        else:
            r["workday_score"] = None

        scsv = sleep_details_csv.get(d_str)
        if scsv:
            r["sleep"] = scsv
        elif w.get("sleepSecs"):
            r["sleep"] = {
                "date": d_str,
                "source": "intervals",
                "actual_s": int(w["sleepSecs"]),
            }
        else:
            r["sleep"] = None

        if r["rhr_int"] is not None:
            r["rhr_val"] = r["rhr_int"]
            r["rhr_kind"] = r["rhr_source"] or "waking"
        elif w.get("restingHR") is not None:
            r["rhr_val"] = int(round(w["restingHR"]))
            r["rhr_kind"] = "waking"
        else:
            r["rhr_val"] = None
            r["rhr_kind"] = None

        r["workouts"] = acts_by_day.get(d_str, [])

    today_str = ref_date.isoformat()
    yest_str = yesterday.isoformat()
    today_rec = all_days[today_str]
    yest_rec = all_days[yest_str]

    # 1. Sleep status (prefer last night ending ref_date, fall back to latest <=2d)
    sleep_days = [
        (d, all_days[d]["sleep"])
        for d in sorted(all_days)
        if d <= today_str and all_days[d].get("sleep")
    ]
    latest_sleep_date, latest_sleep = sleep_days[-1] if sleep_days else (None, None)
    sleep_is_today = latest_sleep_date == today_str
    sleep_lag_days = (ref_date - date.fromisoformat(latest_sleep_date)).days if latest_sleep_date else None
    has_recent_sleep = latest_sleep is not None and sleep_lag_days is not None and sleep_lag_days <= 2

    recent_sleep_hrs = [sl_rec["actual_s"] / 3600.0 for _, sl_rec in sleep_days]
    avg3_sleep_h = statistics.mean(recent_sleep_hrs[-3:]) if recent_sleep_hrs else None

    if not has_recent_sleep:
        sleep_status = "pending"
        sleep_hours = None
    else:
        sleep_hours = latest_sleep["actual_s"] / 3600.0
        if sleep_hours >= 7.0:
            sleep_status = "green"
        elif sleep_hours >= 6.25:
            sleep_status = "green" if (avg3_sleep_h is not None and avg3_sleep_h >= 6.75) else "yellow"
        elif sleep_hours >= 5.0:
            if avg3_sleep_h is not None and avg3_sleep_h >= 6.5 and len(recent_sleep_hrs) >= 2:
                sleep_status = "yellow"
            elif sleep_hours < 5.5 or (avg3_sleep_h is not None and avg3_sleep_h < 6.0):
                sleep_status = "red"
            else:
                sleep_status = "yellow"
        else:
            sleep_status = "red"

    # 2. Dual-baseline RHR status (Sleeping RHR vs Waking RHR, never cross-compared)
    sleep_rhr_days = [
        (d, all_days[d]["rhr_val"])
        for d in sorted(all_days)
        if d <= today_str and all_days[d].get("rhr_val") is not None and all_days[d].get("rhr_kind") == "sleep"
    ]
    waking_rhr_days = [
        (d, all_days[d]["rhr_val"])
        for d in sorted(all_days)
        if d <= today_str and all_days[d].get("rhr_val") is not None and all_days[d].get("rhr_kind") == "waking"
    ]
    sleep_rhr_fresh = bool(sleep_rhr_days) and (ref_date - date.fromisoformat(sleep_rhr_days[-1][0])).days <= 2
    waking_newer = bool(waking_rhr_days) and bool(sleep_rhr_days) and waking_rhr_days[-1][0] > sleep_rhr_days[-1][0]
    if sleep_rhr_fresh and not waking_newer:
        rhr_mode = "sleep"
        active_rhr_days = sleep_rhr_days
    elif waking_rhr_days:
        rhr_mode = "waking"
        active_rhr_days = waking_rhr_days
    elif sleep_rhr_days:
        rhr_mode = "sleep"
        active_rhr_days = sleep_rhr_days
    else:
        rhr_mode = "none"
        active_rhr_days = []

    if active_rhr_days:
        latest_rhr_date, latest_rhr_val = active_rhr_days[-1]
        prior_rhrs = [x[1] for x in active_rhr_days[:-1]]
        rhr_baseline = round(statistics.mean(prior_rhrs), 1) if prior_rhrs else None
        if len(active_rhr_days) < 5 or rhr_baseline is None:
            rhr_status = "building"
            rhr_delta = None
        else:
            rhr_delta = round(latest_rhr_val - rhr_baseline, 1)
            if rhr_delta >= 4.5:
                rhr_status = "red"
            elif rhr_delta >= 2.5:
                rhr_status = "yellow"
            else:
                rhr_status = "green"
    else:
        latest_rhr_date, latest_rhr_val = None, None
        rhr_baseline = None
        rhr_status = "building"
        rhr_delta = None

    watch_off_sleep = not has_recent_sleep and rhr_mode == "waking"
    watch_off_last_night = (not sleep_is_today) and (datetime.now().hour >= 9)

    # 3. Yesterday's combined Gym + Workday load
    y_steps = yest_rec.get("steps")
    y_score = yest_rec.get("workday_score")
    y_workouts = yest_rec.get("workouts", [])
    y_max_rpe = max((w.get("rpe") or 0 for w in y_workouts), default=0)
    y_tot_load = sum((w.get("training_load") or 0 for w in y_workouts))
    heavy_work = (y_score is not None and y_score >= 1.25) or (y_steps is not None and y_steps >= 14000)
    extreme_work = (y_score is not None and y_score >= 1.50) or (y_steps is not None and y_steps >= 17000)
    hard_gym = y_max_rpe >= 8 or y_tot_load >= 50
    high_stacked_load = (heavy_work and hard_gym) or extreme_work

    # 4. Overall Traffic-Light Verdict
    if sleep_status == "red" or rhr_status == "red" or (sleep_status == "yellow" and rhr_status == "yellow"):
        verdict = "RED"
    elif sleep_status == "yellow" or rhr_status == "yellow" or (
        sleep_is_today and high_stacked_load and sleep_hours is not None and sleep_hours < 7.0
    ):
        verdict = "YELLOW"
    else:
        verdict = "GREEN"

    # 5. Crisp, human 1-sentence Action Directive
    rhr_label = "Resting HR"
    if sleep_is_today and latest_sleep is not None:
        sl_hm = fmt_hm(latest_sleep["actual_s"])
        rhr_ok = rhr_status in ("green", "building")
        if verdict == "RED":
            if sleep_status == "red" and rhr_status == "red":
                directive = f"Low sleep ({sl_hm}) and elevated RHR (+{rhr_delta:.0f} bpm) — take a rest day or easy Zone 2 Spin."
            elif rhr_status == "red":
                directive = f"Resting HR spiked +{rhr_delta:.0f} bpm above normal — keep today strictly easy (Zone 2 Spin or rest)."
            else:
                directive = f"Very short sleep ({sl_hm}) — cap today at light movement or push heavy work to tomorrow."
        elif verdict == "YELLOW":
            if rhr_status == "yellow":
                directive = f"Resting HR is slightly up (+{rhr_delta:.1f} bpm) — train as planned, cap top sets at RPE 7."
            elif sleep_hours is not None and sleep_hours < 5.5 and avg3_sleep_h is not None and avg3_sleep_h >= 6.5:
                rhr_bit = " and RHR is calm" if rhr_ok else ""
                directive = f"Short night ({sl_hm}), but your 3-night avg is solid ({avg3_sleep_h:.1f}h){rhr_bit} — train as planned, cap top sets at RPE 7–7.5."
            elif high_stacked_load and sleep_hours is not None and sleep_hours < 7.0:
                directive = f"Big workload yesterday on {sl_hm} sleep — train as planned, trim an accessory set if energy drags."
            else:
                directive = f"Sleep dipped to {sl_hm} — train as planned and aim for an earlier night tonight."
        else:
            if high_stacked_load:
                directive = f"Good sleep ({sl_hm}) absorbed yesterday's workload — cleared to train as planned."
            else:
                directive = "All green — run today's workout at full target intensity."
    elif has_recent_sleep and latest_sleep_date and latest_sleep:
        sl_lbl = datetime.strptime(latest_sleep_date, "%Y-%m-%d").strftime("%b %d").replace(" 0", " ")
        sl_hm = fmt_hm(latest_sleep["actual_s"])
        no_last_night_note = "no overnight watch sleep" if watch_off_last_night else "last night still syncing"
        if verdict == "RED":
            directive = (
                f"Resting HR spiked +{rhr_delta:.0f} bpm — keep today easy (Zone 2 Spin or rest)."
                if rhr_status == "red"
                else f"Prior sleep ({sl_lbl}: {sl_hm}) was short ({no_last_night_note}) — keep today light."
            )
        elif verdict == "YELLOW":
            directive = (
                f"Resting HR is slightly up (+{rhr_delta:.1f} bpm) — train as planned, cap top sets at RPE 7."
                if rhr_status == "yellow"
                else f"Prior sleep ({sl_lbl}: {sl_hm}) dipped a bit ({no_last_night_note}) — gauge feel on warm-ups."
            )
        else:
            directive = f"Prior sleep ({sl_lbl}: {sl_hm}) looks solid ({no_last_night_note}) — cleared to train as planned."
    elif watch_off_sleep:
        if verdict == "RED":
            directive = f"Waking RHR spiked +{rhr_delta:.0f} bpm — keep today strictly easy (Zone 2 Spin or rest)."
        elif verdict == "YELLOW":
            directive = f"Waking RHR is slightly up (+{rhr_delta:.1f} bpm) — train as planned, cap top sets at RPE 7."
        else:
            directive = "Watch charged overnight; waking RHR is steady — run today's workout as planned."
    else:
        if verdict == "RED":
            directive = f"{rhr_label} spiked +{rhr_delta:.0f} bpm — keep today strictly easy (Zone 2 Spin or rest)."
        elif verdict == "YELLOW":
            directive = f"{rhr_label} is slightly up (+{rhr_delta:.1f} bpm) — train as planned, cap top sets at RPE 7."
        else:
            directive = "Morning sleep is still syncing — check how you feel and run today's workout as planned."

    # 6. 5-night sleep strip ending ref_date (or yesterday if today isn't synced yet)
    strip_end = ref_date if sleep_is_today else yesterday
    strip_days = []
    for offset in range(-4, 1):
        d_obj = strip_end + timedelta(days=offset)
        d_str = d_obj.isoformat()
        sl_rec = all_days.get(d_str, {}).get("sleep")
        hrs = round(sl_rec["actual_s"] / 3600.0, 1) if sl_rec else None
        strip_days.append({
            "date": d_str,
            "dow": d_obj.strftime("%a"),
            "hours": hrs,
        })

    return {
        "ref_date": ref_date,
        "yesterday": yesterday,
        "yest_rec": yest_rec,
        "strip_days": strip_days,
        "sleep_count": len(recent_sleep_hrs),
        "latest_sleep_date": latest_sleep_date,
        "latest_sleep": latest_sleep,
        "sleep_is_today": sleep_is_today,
        "has_recent_sleep": has_recent_sleep,
        "sleep_status": sleep_status,
        "avg3_sleep_h": round(avg3_sleep_h, 1) if avg3_sleep_h is not None else None,
        "rhr_mode": rhr_mode,
        "latest_rhr_date": latest_rhr_date,
        "latest_rhr_val": latest_rhr_val,
        "rhr_baseline": rhr_baseline,
        "rhr_status": rhr_status,
        "rhr_delta": rhr_delta,
        "watch_off_sleep": watch_off_sleep,
        "watch_off_last_night": watch_off_last_night,
        "verdict": verdict,
        "directive": directive,
    }


def build_display_fields(ctx: dict) -> dict:
    """Build unified human-readable summary fields for HTML email, ntfy, and plain text."""
    sl = ctx["latest_sleep"] if ctx["has_recent_sleep"] else None
    if ctx["sleep_is_today"] and sl:
        sleep_val = fmt_hm(sl["actual_s"])
        sleep_note = (
            f"3-night avg {ctx['avg3_sleep_h']:.1f}h"
            if (ctx["sleep_count"] >= 2 and ctx["avg3_sleep_h"] is not None)
            else "Last night"
        )
        sleep_col = "#047857" if ctx["sleep_status"] == "green" else ("#b45309" if ctx["sleep_status"] == "yellow" else "#b91c1c")
    elif ctx["has_recent_sleep"] and sl and ctx["latest_sleep_date"]:
        sl_dlbl = datetime.strptime(ctx["latest_sleep_date"], "%Y-%m-%d").strftime("%b %d").replace(" 0", " ")
        sleep_val = fmt_hm(sl["actual_s"])
        sleep_note = f"{sl_dlbl} · Watch off last night" if ctx.get("watch_off_last_night") else f"{sl_dlbl} · Today syncing"
        sleep_col = "#047857" if ctx["sleep_status"] == "green" else ("#b45309" if ctx["sleep_status"] == "yellow" else "#b91c1c")
    elif ctx["watch_off_sleep"]:
        sleep_val = "Watch off"
        sleep_note = "Charged overnight"
        sleep_col = "#64748b"
    else:
        sleep_val = "Syncing…"
        sleep_note = "Waiting on watch"
        sleep_col = "#64748b"

    if ctx["latest_rhr_val"] is not None:
        rhr_val = f"{ctx['latest_rhr_val']} bpm"
        if ctx["rhr_status"] == "building" or ctx["rhr_delta"] is None:
            rhr_note = "Waking floor" if ctx["rhr_mode"] == "waking" else "Calm"
            rhr_col = "#0f172a"
        elif ctx["rhr_status"] == "green":
            rhr_note = "Calm" if ctx["rhr_delta"] <= 0.5 else "Normal"
            rhr_col = "#047857"
        else:
            rhr_note = f"+{ctx['rhr_delta']:.0f} vs normal"
            rhr_col = "#b45309" if ctx["rhr_status"] == "yellow" else "#b91c1c"
    else:
        rhr_val = "—"
        rhr_note = "Pending"
        rhr_col = "#64748b"

    yr = ctx["yest_rec"]
    y_steps = yr.get("steps")
    yest_val = f"{y_steps / 1000.0:.1f}k steps" if y_steps is not None else "—"

    wo_names: list[str] = []
    for w in yr.get("workouts", []):
        lbl = short_workout_name(w)
        if lbl not in wo_names:
            wo_names.append(lbl)
    yest_note = " · ".join(wo_names[:2]) if wo_names else "Rest day"

    return {
        "sleep_val": sleep_val,
        "sleep_note": sleep_note,
        "sleep_col": sleep_col,
        "rhr_val": rhr_val,
        "rhr_note": rhr_note,
        "rhr_col": rhr_col,
        "yest_val": yest_val,
        "yest_note": yest_note,
    }


def render_html(ctx: dict) -> str:
    ref_d = ctx["ref_date"]
    date_label = ref_d.strftime("%a %b %d").replace(" 0", " ")

    themes = {
        "GREEN": ("#065f46", "#10b981", "READY"),
        "YELLOW": ("#92400e", "#f59e0b", "TRAIN SMART"),
        "RED": ("#991b1b", "#ef4444", "RECOVER"),
    }
    hdr_bg, badge_bg, verdict_short = themes[ctx["verdict"]]
    df = build_display_fields(ctx)
    sleep_val, sleep_note, sleep_col = df["sleep_val"], df["sleep_note"], df["sleep_col"]
    rhr_val, rhr_note, rhr_col = df["rhr_val"], df["rhr_note"], df["rhr_col"]
    yest_val, yest_note = df["yest_val"], df["yest_note"]

    def metric_row(label: str, val: str, note: str, val_color: str, border_bottom: bool = True) -> str:
        bb = "border-bottom:1px solid #e2e8f0;" if border_bottom else ""
        return (
            f'<tr>'
            f'<td style="padding:11px 16px;{bb}">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">'
            f'<tr>'
            f'<td style="vertical-align:middle;">'
            f'<div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.05em;color:#64748b;">{html.escape(label)}</div>'
            f'<div style="font-size:21px;font-weight:800;color:{val_color};line-height:1.2;margin-top:2px;">{html.escape(val)}</div>'
            f'</td>'
            f'<td align="right" style="vertical-align:middle;font-size:13px;font-weight:600;color:#475569;padding-left:10px;">'
            f'{html.escape(note)}'
            f'</td>'
            f'</tr>'
            f'</table>'
            f'</td>'
            f'</tr>'
        )

    # 5-Night Sleep Strip cells
    strip_cells = []
    for sd in ctx["strip_days"]:
        h = sd["hours"]
        if h is None:
            bg, fg, h_txt = "#f1f5f9", "#64748b", "—"
        elif h >= 7.0:
            bg, fg, h_txt = "#dcfce7", "#065f46", f"{h:.1f}h"
        elif h >= 6.0:
            bg, fg, h_txt = "#fef3c7", "#92400e", f"{h:.1f}h"
        else:
            bg, fg, h_txt = "#fee2e2", "#991b1b", f"{h:.1f}h"
        strip_cells.append(
            f'<td width="20%" style="padding:0 3px;">'
            f'<div style="background:{bg};border-radius:8px;padding:7px 2px;text-align:center;">'
            f'<div style="font-size:10px;font-weight:700;color:{fg};opacity:0.85;">{html.escape(sd["dow"])}</div>'
            f'<div style="font-size:13px;font-weight:800;color:{fg};margin-top:2px;">{html.escape(h_txt)}</div>'
            f'</div>'
            f'</td>'
        )

    return f"""<!DOCTYPE html>
<html>
<head><meta name="viewport" content="width=device-width,initial-scale=1.0"></head>
<body style="margin:0;padding:10px;background:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#0f172a;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:420px;margin:0 auto;background:#ffffff;border-radius:14px;overflow:hidden;border:1px solid #cbd5e1;">
    <!-- Traffic-Light Header -->
    <tr>
      <td style="background:{hdr_bg};padding:15px 16px;color:#ffffff;">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
          <tr>
            <td style="vertical-align:middle;">
              <span style="display:inline-block;background:{badge_bg};color:#ffffff;font-size:11px;font-weight:800;letter-spacing:0.06em;padding:4px 10px;border-radius:999px;">{verdict_short}</span>
            </td>
            <td align="right" style="vertical-align:middle;font-size:12px;color:#e2e8f0;font-weight:600;">
              {html.escape(date_label)}
            </td>
          </tr>
        </table>
        <div style="margin-top:10px;font-size:15px;line-height:1.4;font-weight:600;color:#ffffff;">
          {html.escape(ctx["directive"])}
        </div>
      </td>
    </tr>

    <!-- 3 Clean Rows -->
    {metric_row("Sleep", sleep_val, sleep_note, sleep_col, border_bottom=True)}
    {metric_row("Resting HR", rhr_val, rhr_note, rhr_col, border_bottom=True)}
    {metric_row("Yesterday", yest_val, yest_note, "#0f172a", border_bottom=True)}

    <!-- 5-Night Sleep Strip -->
    <tr>
      <td style="padding:11px 13px 10px;">
        <div style="font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:0.05em;color:#64748b;margin:0 3px 7px;">Last 5 Nights</div>
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
          <tr>
            {''.join(strip_cells)}
          </tr>
        </table>
      </td>
    </tr>

    <!-- Quiet Footer Link -->
    <tr>
      <td style="padding:4px 16px 14px;text-align:center;">
        <a href="https://intervals.icu" style="font-size:12px;font-weight:600;color:#64748b;text-decoration:none;">Open Intervals.icu →</a>
      </td>
    </tr>
  </table>
</body>
</html>"""


def send_gmail_brief(subject: str, plain_body: str, html_body: str) -> None:
    cfg = wsb.load_email_config()
    gmail = cfg["gmail"]
    user = gmail["email"]
    pwd = gmail["app_password"]

    msg = MIMEMultipart("alternative")
    msg["From"] = f"Armory Fit Coach <{user}>"
    msg["To"] = wsb.RECIPIENT_EMAIL
    msg["Subject"] = subject
    msg.attach(MIMEText(plain_body, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    with smtplib.SMTP("smtp.gmail.com", 587, timeout=20) as server:
        server.starttls()
        server.login(user, pwd)
        server.sendmail(user, [wsb.RECIPIENT_EMAIL], msg.as_string())


def send_ntfy_readiness(ctx: dict) -> None:
    emoji = {"GREEN": "🟢", "YELLOW": "🟡", "RED": "🔴"}[ctx["verdict"]]
    short_verdict = {"GREEN": "Ready", "YELLOW": "Train Smart", "RED": "Recover"}[ctx["verdict"]]
    df = build_display_fields(ctx)

    sl = ctx["latest_sleep"] if ctx["has_recent_sleep"] else None
    if ctx["sleep_is_today"] and sl:
        sl_txt = df["sleep_val"]
    elif sl and ctx["latest_sleep_date"]:
        sl_dlbl = datetime.strptime(ctx["latest_sleep_date"], "%Y-%m-%d").strftime("%b %d").replace(" 0", " ")
        sl_txt = f"{df['sleep_val']} ({sl_dlbl})"
    else:
        sl_txt = df["sleep_val"]

    rhr_num = ctx["latest_rhr_val"]
    rhr_txt = f"RHR {rhr_num}" if rhr_num is not None else "RHR —"
    title = f"{emoji} {sl_txt} · {rhr_txt} — {short_verdict}"

    last5 = " · ".join(
        f"{sd['dow']} {sd['hours']:.1f}h" if sd["hours"] is not None else f"{sd['dow']} —"
        for sd in ctx["strip_days"]
    )
    body = (
        f"{ctx['directive']}\n\n"
        f"Sleep: {df['sleep_val']} ({df['sleep_note']}) · RHR: {df['rhr_val']} ({df['rhr_note']})\n"
        f"Yesterday: {df['yest_val']} · {df['yest_note']}\n"
        f"Last 5: {last5}"
    )

    url = f"https://ntfy.sh/{wsb.NTFY_TOPIC}"
    headers = {
        "Title": title.encode("utf-8"),
        "Priority": "high" if ctx["verdict"] == "RED" else "default",
        "Tags": "heart",
        "Actions": "view, Intervals.icu, https://intervals.icu",
    }
    req = urllib.request.Request(url, data=body.encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=12) as resp:
        if resp.status != 200:
            raise RuntimeError(f"ntfy returned HTTP {resp.status}")


def main() -> int:
    log = _configure_brief_log()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Daily Armory Fit Readiness Glance")
    parser.add_argument("--date", default="", help="Override reference date (YYYY-MM-DD)")
    parser.add_argument("--sync-rhr", action="store_true", help="Sync yesterday's sleeping RHR before generating brief")
    parser.add_argument("--wait-sleep-mins", type=int, default=0, help="Wait up to N mins for today's sleep sync")
    parser.add_argument("--wait-until", default="", help="Poll until local wall-clock HH:MM (e.g. 10:00) for today's sleep")
    parser.add_argument("--poll-mins", type=int, default=15, help="Minutes between sleep sync checks while waiting")
    parser.add_argument("--preview-dir", default="", help="Write preview.html to this folder")
    parser.add_argument("--deliver", action="store_true", help="Send Gmail HTML + 1-line ntfy push")
    parser.add_argument("--dry-run", action="store_true", help="Compute and render without sending messages")
    args = parser.parse_args()

    try:
        ref_date = date.fromisoformat(args.date) if args.date else date.today()
        log.info("Starting Daily Readiness Brief for %s (sync_rhr=%s, deliver=%s, dry_run=%s)", ref_date.isoformat(), args.sync_rhr, args.deliver, args.dry_run)

        if (args.wait_until or args.wait_sleep_mins > 0) and not args.date:
            wait_for_sleep(
                ref_date,
                wait_mins=args.wait_sleep_mins,
                wait_until=args.wait_until,
                poll_mins=args.poll_mins,
            )

        if args.sync_rhr:
            sync_ns = argparse.Namespace(days=14, force=False, dry_run=args.dry_run)
            wsb.cmd_sync_rhr(sync_ns)

        ctx = collect_brief_context(ref_date)
        email_html = render_html(ctx)

        if args.preview_dir:
            out_dir = Path(args.preview_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            preview_file = out_dir / "preview.html"
            preview_file.write_text(email_html, encoding="utf-8")
            print(f"Preview written: {preview_file}")

        sl = ctx["latest_sleep"] if ctx["has_recent_sleep"] else None
        if ctx["sleep_is_today"] and sl:
            sl_str = fmt_hm(sl["actual_s"])
        elif sl and ctx["latest_sleep_date"]:
            sl_dlbl = datetime.strptime(ctx["latest_sleep_date"], "%Y-%m-%d").strftime("%b %d").replace(" 0", " ")
            sl_str = f"{fmt_hm(sl['actual_s'])} ({sl_dlbl})"
        elif ctx["watch_off_sleep"]:
            sl_str = "Watch off"
        else:
            sl_str = "Syncing"
        rhr_val = ctx["latest_rhr_val"]
        rhr_str = f"{rhr_val} bpm" if rhr_val is not None else "—"
        subject = f"Armory Readiness ({ref_date.strftime('%a %b %d').replace(' 0', ' ')}) — {ctx['verdict']} · {sl_str} · RHR {rhr_str}"
        plain_body = (
            f"{ctx['verdict']} — {ctx['directive']}\n"
            f"Sleep: {sl_str} | Resting HR: {rhr_str} | Yesterday steps: {ctx['yest_rec'].get('steps')}\n"
            f"Open Intervals.icu: https://intervals.icu\n"
        )

        print(f"Subject: {subject}")
        print(f"Directive: {ctx['directive']}")
        print(f"HTML bytes: {len(email_html.encode('utf-8'))}")

        if args.deliver and not args.dry_run:
            send_gmail_brief(subject, plain_body, email_html)
            print(f"[+] Sent mobile email to {wsb.RECIPIENT_EMAIL}")
            send_ntfy_readiness(ctx)
            print(f"[+] Sent ntfy push to '{wsb.NTFY_TOPIC}'")

        log.info("Completed Daily Readiness Brief: %s | %s", subject, ctx["directive"])
        return 0
    except Exception as exc:
        log.exception("Daily Readiness Brief failed: %s", exc)
        if args.deliver and not args.dry_run:
            _send_brief_error_ntfy(f"{type(exc).__name__}: {exc}")
        print(f"[ERROR] Daily Readiness Brief failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
