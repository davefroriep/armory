#!/usr/bin/env python3
"""
Daily Armory Fit Readiness & Load One-Pager (Gmail HTML + CID Charts + 1-line ntfy).

Pulls Intervals.icu wellness & workouts, Health Sync 1-min HR CSVs, and
Health Sync Sleep CSVs to generate an executive 5-second visual brief.
"""

from __future__ import annotations

import argparse
import csv
from datetime import date, datetime, timedelta
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import glob
import html
import os
from pathlib import Path
import re
import smtplib
import statistics
import sys
import time
import urllib.request

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import weekly_sc_brief as wsb


def fmt_hm(seconds: int | float | None) -> str:
    if seconds is None:
        return "—"
    s = int(round(seconds))
    h, rem = divmod(s, 3600)
    m = rem // 60
    return f"{h}h {m:02d}m" if h else f"{m}m"


def load_sleep_details(start_date: date, end_date: date) -> dict[str, dict]:
    """Parse Health Sync Sleep CSVs keyed by wake date (YYYY-MM-DD)."""
    if not wsb.HEALTH_SYNC_SLEEP_DIR.exists():
        return {}
    best_by_day: dict[str, dict] = {}
    for fpath in sorted(glob.glob(str(wsb.HEALTH_SYNC_SLEEP_DIR / "Sleep *.csv"))):
        try:
            segs: list[tuple[datetime, datetime, int, str]] = []
            with open(fpath, "r", encoding="utf-8", errors="replace") as f:
                reader = csv.reader(f)
                next(reader, None)
                for row in reader:
                    if len(row) < 4:
                        continue
                    dt = datetime.strptime(row[0].strip(), "%Y.%m.%d %H:%M:%S")
                    dur = int(round(float(row[2])))
                    stage = row[3].strip().lower()
                    segs.append((dt, dt + timedelta(seconds=dur), dur, stage))
            if not segs:
                continue
            start_dt = min(s[0] for s in segs)
            end_dt = max(s[1] for s in segs)
            wake_day = end_dt.date()
            if not (start_date <= wake_day <= end_date):
                continue
            span_s = int((end_dt - start_dt).total_seconds())
            totals = {"deep": 0, "rem": 0, "light": 0, "awake": 0}
            awake_bouts = 0
            awakenings_3m = 0
            for _, _, dur, st in segs:
                if st in totals:
                    totals[st] += dur
                if st == "awake":
                    awake_bouts += 1
                    if dur >= 180:
                        awakenings_3m += 1
            actual_s = totals["deep"] + totals["rem"] + totals["light"]
            eff = round(100.0 * actual_s / span_s, 1) if span_s > 0 else None
            key = wake_day.isoformat()
            rec = {
                "date": key,
                "source": "csv",
                "start_dt": start_dt,
                "end_dt": end_dt,
                "span_s": span_s,
                "actual_s": actual_s,
                "efficiency": eff,
                "deep_s": totals["deep"],
                "rem_s": totals["rem"],
                "light_s": totals["light"],
                "awake_s": totals["awake"],
                "awake_bouts": awake_bouts,
                "awakenings_3m": awakenings_3m,
            }
            if key not in best_by_day or span_s > best_by_day[key]["span_s"]:
                best_by_day[key] = rec
        except Exception:
            continue
    return best_by_day


def has_today_sleep(today: date) -> bool:
    """Quick check whether today's sleep is present in Sleep CSVs or Intervals.icu."""
    d_str = today.isoformat()
    if load_sleep_details(today, today).get(d_str):
        return True
    try:
        athlete_id, api_key = wsb.load_intervals_creds()
        row = wsb.intervals_request(
            "GET",
            f"/athlete/{athlete_id}/wellness/{d_str}",
            api_key,
        )
        if isinstance(row, dict) and row.get("sleepSecs"):
            return True
    except Exception:
        pass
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
            if not load_sleep_details(today, today).get(today.isoformat()):
                time.sleep(30)
            print(f"Sleep detected for {today.isoformat()}!")
            return
    print("Sleep wait window elapsed; proceeding with latest available data.")


def short_workout_tag(act: dict) -> tuple[str, str]:
    """Return (short_label, kind) for Chart 2 gym badges."""
    name = act.get("name") or ""
    atype = act.get("type") or ""
    desc = act.get("description") or ""
    has_pr = "PR" in desc or "★" in desc
    star = "*" if has_pr else ""
    if atype == "WeightTraining":
        nl = name.lower()
        if "lower 1" in nl:
            return f"L1{star}", "strength"
        if "lower 2" in nl:
            return f"L2{star}", "strength"
        if "upper 1" in nl:
            return f"U1{star}", "strength"
        if "upper 2" in nl:
            return f"U2{star}", "strength"
        return f"Lift{star}", "strength"
    nl = name.lower()
    if "z2" in nl or "spin" in nl or "calibration" in nl:
        return "Z2", "z2"
    if "4×4" in name or "4x4" in nl or "z5" in nl or "airbike" in nl or "billat" in nl or "5×3" in name:
        return "Z5", "z5"
    return (name[:4] or "Cardio"), "z2"


def collect_brief_context(ref_date: date) -> dict:
    athlete_id, api_key = wsb.load_intervals_creds()
    yesterday = ref_date - timedelta(days=1)
    chart_start = ref_date - timedelta(days=13)
    base_start = ref_date - timedelta(days=34)

    hr_by_day = wsb.load_health_sync_hr(base_start - timedelta(days=1), ref_date)
    sleep_windows = wsb.load_health_sync_sleep_windows(base_start, ref_date)
    sleep_details_csv = load_sleep_details(base_start, ref_date)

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

    # Compute 30d workday baseline (prior to yesterday or across available prior days)
    prior_days = [all_days[d] for d in sorted(all_days) if d < yesterday.isoformat()]
    steps_vals = [float(r["steps"]) for r in prior_days if r.get("steps") is not None]
    min100_vals = [float(r["work_min_100"]) for r in prior_days if r.get("work_min_100") is not None]
    b_steps_mean = statistics.mean(steps_vals) if steps_vals else 10000.0
    b_min100_mean = max(statistics.mean(min100_vals) if min100_vals else 20.0, 10.0)

    # Merge Sleep details (CSV preferred, Intervals.icu fallback) + workday_score + workouts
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
                "start_dt": None,
                "end_dt": None,
                "span_s": None,
                "actual_s": int(w["sleepSecs"]),
                "efficiency": None,
                "deep_s": int(w["DeepSleep"]) if w.get("DeepSleep") is not None else None,
                "rem_s": int(w["REMSleep"]) if w.get("REMSleep") is not None else None,
                "light_s": int(w["LightSleep"]) if w.get("LightSleep") is not None else None,
                "awake_s": None,
                "awake_bouts": None,
                "awakenings_3m": None,
            }
        else:
            r["sleep"] = None

        # Effective RHR for display/charting: computed min10m, else existing Intervals restingHR
        if r["rhr_int"] is not None:
            r["rhr_val"] = r["rhr_int"]
            r["rhr_kind"] = r["rhr_source"] or "waking"
        elif w.get("restingHR") is not None:
            r["rhr_val"] = int(round(w["restingHR"]))
            r["rhr_kind"] = "waking"
        else:
            r["rhr_val"] = None
            r["rhr_kind"] = None

        r["avg_sleep_hr_eff"] = (
            r["avg_sleeping_hr"]
            if r["avg_sleeping_hr"] is not None
            else (int(round(w["avgSleepingHR"])) if w.get("avgSleepingHR") is not None else None)
        )
        r["active_energy"] = round(w["ActiveEnergy"]) if w.get("ActiveEnergy") is not None else None
        r["workouts"] = acts_by_day.get(d_str, [])

    # Evaluate Readiness Signals
    today_str = ref_date.isoformat()
    yest_str = yesterday.isoformat()
    today_rec = all_days[today_str]
    yest_rec = all_days[yest_str]

    # 1. Sleep status (prefer last night ending ref_date, fall back to latest recent night <=2d)
    sleep_days = [
        (d, all_days[d]["sleep"])
        for d in sorted(all_days)
        if d <= today_str and all_days[d].get("sleep")
    ]
    latest_sleep_date, latest_sleep = sleep_days[-1] if sleep_days else (None, None)
    sleep_is_today = latest_sleep_date == today_str
    sleep_lag_days = (ref_date - date.fromisoformat(latest_sleep_date)).days if latest_sleep_date else None
    has_recent_sleep = latest_sleep is not None and sleep_lag_days is not None and sleep_lag_days <= 2

    recent_sleep_hrs = [
        sl_rec["actual_s"] / 3600.0
        for _, sl_rec in sleep_days
    ]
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
        elif sleep_hours >= 5.5:
            sleep_status = "red" if (avg3_sleep_h is not None and avg3_sleep_h < 6.0) else "yellow"
        else:
            sleep_status = "red"

    # 2. Dual-baseline RHR status (Sleeping RHR vs Waking RHR, never cross-compared)
    sleep_rhr_days = [
        (d, all_days[d]["rhr_val"], all_days[d].get("avg_sleep_hr_eff"))
        for d in sorted(all_days)
        if d <= today_str and all_days[d].get("rhr_val") is not None and all_days[d].get("rhr_kind") == "sleep"
    ]
    waking_rhr_days = [
        (d, all_days[d]["rhr_val"], None)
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
        latest_rhr_date, latest_rhr_val, latest_avg_sleep_hr = active_rhr_days[-1]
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
        latest_rhr_date, latest_rhr_val, latest_avg_sleep_hr = None, None, None
        rhr_baseline = None
        rhr_status = "building"
        rhr_delta = None

    latest_sleep_rhr = latest_rhr_val if rhr_mode == "sleep" else None
    sleep_rhr_baseline = rhr_baseline if rhr_mode == "sleep" else None
    watch_off_sleep = not has_recent_sleep and rhr_mode == "waking"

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

    # 5. Crisp 1-sentence Action Directive
    rhr_label = "Sleeping RHR" if rhr_mode == "sleep" else "Waking RHR"
    if sleep_is_today:
        if verdict == "RED":
            if sleep_status == "red" and rhr_status == "red":
                directive = f"Take a recovery day or swap today's session to light Zone 2 (128–130 W) — sleep and {rhr_label.lower()} both signal strain."
            elif rhr_status == "red":
                directive = f"{rhr_label} spiked +{rhr_delta:.0f} bpm above baseline — keep today strictly easy (Zone 2 Spin or extra rest)."
            else:
                directive = "Short sleep (<5.5h) — cap today at light movement or push heavy work to tomorrow."
        elif verdict == "YELLOW":
            if rhr_status == "yellow":
                directive = f"{rhr_label} is elevated (+{rhr_delta:.1f} bpm) — run today's plan but cap working sets at RPE 7 and skip extra finishers."
            elif high_stacked_load and sleep_hours is not None and sleep_hours < 7.0:
                directive = "Heavy jobsite/gym load yesterday with <7h sleep — train as planned, trim 1 accessory set if bar speed drags."
            else:
                directive = "Sleep dipped slightly under 7h — proceed with today's session and prioritize an earlier lights-out tonight."
        else:
            if high_stacked_load:
                directive = "Solid sleep absorbed yesterday's heavy combined load — cleared to train as programmed."
            else:
                directive = "All green — run today's scheduled Armory Fit session at full target intensity."
    elif has_recent_sleep and latest_sleep_date and latest_sleep:
        sl_lbl = datetime.strptime(latest_sleep_date, "%Y-%m-%d").strftime("%b %d").replace(" 0", " ")
        sl_hm = fmt_hm(latest_sleep["actual_s"])
        eff_txt = f", {latest_sleep['efficiency']:.0f}% eff" if latest_sleep.get("efficiency") is not None else ""
        rhr_txt = (
            f" and {latest_rhr_val} bpm {'sleeping' if rhr_mode == 'sleep' else 'waking'} RHR"
            if latest_rhr_val is not None
            else ""
        )
        if verdict == "RED":
            if sleep_status == "red" and rhr_status == "red":
                directive = f"Latest logged sleep ({sl_lbl}: {sl_hm}) and {rhr_label.lower()} both signal strain (last night still syncing) — take a recovery day or light Zone 2 (128–130 W)."
            elif rhr_status == "red":
                directive = f"{rhr_label} spiked +{rhr_delta:.0f} bpm above baseline — keep today strictly easy (Zone 2 Spin or extra rest)."
            else:
                directive = f"Latest logged sleep ({sl_lbl}) dropped to {sl_hm} (last night still syncing) — cap today at light movement or push heavy work to tomorrow."
        elif verdict == "YELLOW":
            if rhr_status == "yellow":
                directive = f"{rhr_label} is elevated (+{rhr_delta:.1f} bpm) — run today's plan but cap working sets at RPE 7 and skip extra finishers."
            else:
                directive = f"Latest logged sleep ({sl_lbl}) dipped to {sl_hm} (last night still syncing) — proceed with today's session and prioritize an earlier lights-out tonight."
        else:
            if high_stacked_load:
                directive = f"Heavy load yesterday; latest logged sleep ({sl_lbl}: {sl_hm}{eff_txt}) was solid — last night is still syncing, so gauge morning feel before pushing top sets."
            else:
                directive = f"Latest logged sleep ({sl_lbl}: {sl_hm}{eff_txt}){rhr_txt} looks solid — last night is still syncing, cleared to run today's Armory Fit session if you feel rested."
    elif watch_off_sleep:
        if verdict == "RED" and rhr_status == "red":
            directive = f"Waking RHR spiked +{rhr_delta:.0f} bpm above baseline — keep today strictly easy (Zone 2 Spin or extra rest)."
        elif verdict == "YELLOW" and rhr_status == "yellow":
            directive = f"Waking RHR is elevated (+{rhr_delta:.1f} bpm) — run today's plan but cap working sets at RPE 7 and skip extra finishers."
        elif high_stacked_load:
            directive = "Heavy load yesterday (watch charged overnight) — waking RHR looks steady, gauge morning feel before pushing top sets."
        else:
            directive = "Waking RHR looks steady (watch charged overnight) — run today's scheduled Armory Fit session as planned."
    else:
        if verdict == "RED" and rhr_status == "red":
            directive = f"{rhr_label} spiked +{rhr_delta:.0f} bpm above baseline — keep today strictly easy (Zone 2 Spin or extra rest)."
        elif verdict == "YELLOW" and rhr_status == "yellow":
            directive = f"{rhr_label} is elevated (+{rhr_delta:.1f} bpm) — run today's plan but cap working sets at RPE 7 and skip extra finishers."
        else:
            directive = "Morning sleep hasn't synced yet — check how you feel and run the scheduled Armory Fit session as planned."

    # 6. Weight trend
    wt_vals = [
        (d, all_days[d]["weight_lbs"])
        for d in sorted(all_days)
        if d <= today_str and all_days[d].get("weight_lbs") is not None
    ]
    latest_wt = wt_vals[-1] if wt_vals else None
    wt_7d = [w for d, w in wt_vals if d >= (ref_date - timedelta(days=6)).isoformat()]
    wt_30d = [w for _, w in wt_vals]

    chart_end = ref_date if (sleep_is_today or today_rec.get("rhr_kind") == "sleep") else yesterday
    chart_start = chart_end - timedelta(days=13)
    chart_days = [all_days[(chart_start + timedelta(days=i)).isoformat()] for i in range(14)]
    load_chart_start = yesterday - timedelta(days=13)
    load_chart_days = [all_days[(load_chart_start + timedelta(days=i)).isoformat()] for i in range(14)]

    return {
        "ref_date": ref_date,
        "yesterday": yesterday,
        "today_rec": today_rec,
        "yest_rec": yest_rec,
        "chart_days": chart_days,
        "load_chart_days": load_chart_days,
        "sleep_count": len(recent_sleep_hrs),
        "latest_sleep_date": latest_sleep_date,
        "latest_sleep": latest_sleep,
        "sleep_is_today": sleep_is_today,
        "sleep_lag_days": sleep_lag_days,
        "has_recent_sleep": has_recent_sleep,
        "sleep_status": sleep_status,
        "sleep_hours": sleep_hours,
        "avg3_sleep_h": round(avg3_sleep_h, 2) if avg3_sleep_h is not None else None,
        "sleep_rhr_count": len(sleep_rhr_days),
        "rhr_mode": rhr_mode,
        "rhr_sample_count": len(active_rhr_days),
        "latest_rhr_date": latest_rhr_date,
        "latest_rhr_val": latest_rhr_val,
        "latest_sleep_rhr": latest_sleep_rhr,
        "latest_avg_sleep_hr": latest_avg_sleep_hr,
        "rhr_baseline": rhr_baseline,
        "sleep_rhr_baseline": sleep_rhr_baseline,
        "rhr_status": rhr_status,
        "rhr_delta": rhr_delta,
        "watch_off_sleep": watch_off_sleep,
        "high_stacked_load": high_stacked_load,
        "b_steps_mean": round(b_steps_mean),
        "b_min100_mean": round(b_min100_mean, 1),
        "weight": {
            "latest": latest_wt,
            "avg7": round(statistics.mean(wt_7d), 1) if wt_7d else None,
            "avg30": round(statistics.mean(wt_30d), 1) if wt_30d else None,
        },
        "verdict": verdict,
        "directive": directive,
    }


def render_charts(ctx: dict, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    days = ctx["chart_days"]
    xs = list(range(len(days)))
    x_labels = [datetime.strptime(d["date"], "%Y-%m-%d").strftime("%m/%d").lstrip("0").replace("/0", "/") for d in days]
    # Keep concise labels like 11/21, 12/4
    x_labels = [
        f"{int(d['date'][5:7])}/{int(d['date'][8:10])}" for d in days
    ]

    plt.rcParams["font.sans-serif"] = ["Segoe UI", "DejaVu Sans", "Arial"]
    plt.rcParams["axes.unicode_minus"] = False

    # === CHART 1: 14-Day Sleep & Resting Heart Rate ===
    c1_path = out_dir / "chart_readiness.png"
    fig, ax1 = plt.subplots(figsize=(6.4, 2.85), dpi=200)
    fig.patch.set_facecolor("#ffffff")
    ax1.set_facecolor("#f8fafc")

    sleep_hrs = [
        (d["sleep"]["actual_s"] / 3600.0) if d.get("sleep") else 0.0 for d in days
    ]
    bar_colors = []
    for h in sleep_hrs:
        if h <= 0:
            bar_colors.append("#e2e8f0")
        elif h >= 7.0:
            bar_colors.append("#10b981")
        elif h >= 6.0:
            bar_colors.append("#f59e0b")
        else:
            bar_colors.append("#ef4444")

    ax1.bar(xs, sleep_hrs, width=0.56, color=bar_colors, alpha=0.88, zorder=2, edgecolor="none")
    ax1.axhline(7.0, color="#059669", linestyle="--", linewidth=1.1, alpha=0.55, zorder=1)
    ax1.text(-0.48, 7.18, "7.0h target", fontsize=7.0, color="#047857", fontweight="bold",
             bbox=dict(boxstyle="round,pad=0.14", facecolor="#f8fafc", edgecolor="none", alpha=0.9), zorder=3)

    max_sleep = max(sleep_hrs) if any(sleep_hrs) else 8.0
    ax1.set_ylim(0, max(9.8, max_sleep + 1.8))
    ax1.set_ylabel("Sleep (hrs)", fontsize=8.5, fontweight="bold", color="#047857", labelpad=4)
    ax1.tick_params(axis="y", labelsize=8, colors="#475569", length=0)
    ax1.tick_params(axis="x", labelsize=7.5, colors="#475569", length=0, pad=5)
    ax1.set_xticks(xs)
    ax1.set_xticklabels(x_labels)
    ax1.set_xlim(-0.6, len(xs) - 0.4)
    ax1.grid(axis="y", color="#e2e8f0", linewidth=0.7, zorder=0)
    for spine in ("top", "right", "left"):
        ax1.spines[spine].set_visible(False)
    ax1.spines["bottom"].set_color("#cbd5e1")

    for i, h in enumerate(sleep_hrs):
        if h > 0:
            y_pos = h + 0.16 if h < 8.3 else h - 0.55
            txt_col = "#0f172a" if h < 8.3 else "#ffffff"
            ax1.text(i, y_pos, f"{h:.1f}h", ha="center", va="bottom" if h < 8.3 else "top",
                     fontsize=7.4, fontweight="bold", color=txt_col, zorder=5)

    # Right axis: RHR (split Sleep RHR vs Waking RHR; drop waking points when Sleep RHR is primary >=3 nights)
    ax2 = ax1.twinx()
    hide_waking = (ctx["rhr_mode"] == "sleep" and ctx["sleep_rhr_count"] >= 3)
    rhr_vals = [
        (d.get("rhr_val") if (not hide_waking or d.get("rhr_kind") == "sleep") else None)
        for d in days
    ]
    rhr_kinds = [d.get("rhr_kind") for d in days]
    valid_rhrs = [v for v in rhr_vals if v is not None]
    if valid_rhrs:
        r_min = min(valid_rhrs)
        r_max = max(valid_rhrs)
        if hide_waking:
            ax2.set_ylim(max(38, r_min - 5), r_max + 6)
        else:
            ax2.set_ylim(max(40, r_min - 6), max(78, r_max + 7))
    else:
        ax2.set_ylim(45, 80)

    if ctx["rhr_sample_count"] >= 5 and ctx["rhr_baseline"] is not None:
        b = ctx["rhr_baseline"]
        band_col = "#dbeafe" if ctx["rhr_mode"] == "sleep" else "#e2e8f0"
        ax2.axhspan(b - 2.0, b + 2.0, color=band_col, alpha=0.45, zorder=1)

    # Plot connecting segments ONLY between points of the same source (no fake waking->sleep cliff)
    for i in range(len(days) - 1):
        if rhr_vals[i] is not None and rhr_vals[i + 1] is not None and rhr_kinds[i] == rhr_kinds[i + 1]:
            is_sleep_seg = rhr_kinds[i] == "sleep"
            ax2.plot(
                [i, i + 1],
                [rhr_vals[i], rhr_vals[i + 1]],
                color="#1d4ed8" if is_sleep_seg else "#94a3b8",
                linestyle="-" if is_sleep_seg else "--",
                linewidth=2.3 if is_sleep_seg else 1.4,
                zorder=4,
            )

    for i, (v, k) in enumerate(zip(rhr_vals, rhr_kinds)):
        if v is None:
            continue
        is_sleep = k == "sleep"
        ax2.plot(
            i, v, marker="o",
            markersize=6.2 if is_sleep else 4.6,
            markerfacecolor="#1d4ed8" if is_sleep else "#ffffff",
            markeredgecolor="#1d4ed8" if is_sleep else "#64748b",
            markeredgewidth=1.6,
            zorder=6,
        )
        # Smart label placement: label sleep points, local extrema, endpoints, skipping crowded waking neighbors
        is_edge = (i == 0 or i == len(days) - 1 or (i > 0 and rhr_vals[i - 1] is None) or (i < len(days) - 1 and rhr_vals[i + 1] is None))
        is_extrema = valid_rhrs and (v == min(valid_rhrs) or v == max(valid_rhrs))
        show_lbl = is_sleep or is_edge or is_extrema or (i % 2 == 0)
        if show_lbl:
            y_lo, y_hi = ax2.get_ylim()
            dy = 1.6 if v < (y_hi - 4.5) else -2.8
            va = "bottom" if dy > 0 else "top"
            ax2.text(
                i, v + dy, f"{v}",
                ha="center", va=va,
                fontsize=7.3 if is_sleep else 6.8,
                fontweight="bold" if is_sleep else "semibold",
                color="#1e3a8a" if is_sleep else "#475569",
                bbox=dict(boxstyle="round,pad=0.14", facecolor="#ffffff", edgecolor="none", alpha=0.82),
                zorder=7,
            )

    ax2.set_ylabel("RHR (bpm)", fontsize=8.5, fontweight="bold", color="#1d4ed8", labelpad=5)
    ax2.tick_params(axis="y", labelsize=8, colors="#1d4ed8", length=0)
    for spine in ("top", "right", "left", "bottom"):
        ax2.spines[spine].set_visible(False)

    fig.text(0.09, 0.935, "14-Day Sleep Duration & Resting Heart Rate", fontsize=10.5,
             fontweight="bold", color="#0f172a")
    leg_handles = [
        mpatches.Patch(color="#10b981", label="Sleep ≥7h"),
        mpatches.Patch(color="#f59e0b", label="Sleep <7h"),
        plt.Line2D([0], [0], color="#1d4ed8", marker="o", markersize=5, lw=2, label="Sleep RHR"),
    ]
    if not hide_waking:
        leg_handles.append(
            plt.Line2D([0], [0], color="#94a3b8", marker="o", markersize=4.5, markerfacecolor="#fff",
                       markeredgecolor="#64748b", lw=1.3, ls="--", label="Waking RHR")
        )
    fig.legend(handles=leg_handles, loc="upper left", bbox_to_anchor=(0.082, 0.90),
               ncol=len(leg_handles), frameon=False, fontsize=7.2, handlelength=1.3, columnspacing=1.0)
    fig.subplots_adjust(left=0.09, right=0.91, top=0.77, bottom=0.14)
    fig.savefig(c1_path, dpi=200)
    plt.close(fig)

    # === CHART 2: 14-Day Combined Jobsite & Gym Load (Completed Days Ending Yesterday) ===
    c2_path = out_dir / "chart_load.png"
    load_days = ctx["load_chart_days"]
    l_xs = list(range(len(load_days)))
    l_labels = [f"{int(d['date'][5:7])}/{int(d['date'][8:10])}" for d in load_days]

    fig, ax = plt.subplots(figsize=(6.4, 2.85), dpi=200)
    fig.patch.set_facecolor("#ffffff")
    ax.set_facecolor("#f8fafc")

    steps_k = [((d["steps"] or 0) / 1000.0) for d in load_days]
    s_colors = ["#f59e0b" if s >= 14.0 else ("#94a3b8" if s > 0 else "#e2e8f0") for s in steps_k]
    ax.bar(l_xs, steps_k, width=0.56, color=s_colors, alpha=0.85, zorder=2)
    ax.axhline(14.0, color="#d97706", linestyle="--", linewidth=1.0, alpha=0.55, zorder=1)
    ax.text(len(l_xs) - 0.32, 14.0, "14k", ha="left", va="center", fontsize=7.2,
            color="#b45309", fontweight="bold", clip_on=False, zorder=3)

    max_sk = max(steps_k) if any(steps_k) else 16.0
    y_top = max(25.5, max_sk * 1.52)
    ax.set_ylim(0, y_top)
    ax.set_ylabel("Steps (k)", fontsize=8.5, fontweight="bold", color="#334155", labelpad=4)
    ax.tick_params(axis="y", labelsize=8, colors="#475569", length=0)
    ax.tick_params(axis="x", labelsize=7.5, colors="#475569", length=0, pad=5)
    ax.set_xticks(l_xs)
    ax.set_xticklabels(l_labels)
    ax.set_xlim(-0.6, len(l_xs) - 0.4)
    ax.grid(axis="y", color="#e2e8f0", linewidth=0.7, zorder=0)
    for spine in ("top", "right", "left"):
        ax.spines[spine].set_visible(False)
    ax.spines["bottom"].set_color("#cbd5e1")

    for i, sk in enumerate(steps_k):
        if sk > 0.2:
            ax.text(i, sk + y_top * 0.016, f"{sk:.1f}k", ha="center", va="bottom",
                    fontsize=6.9, fontweight="bold" if sk >= 14.0 else "semibold",
                    color="#92400e" if sk >= 14.0 else "#334155", zorder=4)

    # Top Gym Ribbon (guaranteed clear of step labels)
    kind_palette = {
        "strength": "#6d28d9",
        "z5": "#e11d48",
        "z2": "#0284c7",
    }
    ribbon_base = y_top * 0.925
    ribbon_step = y_top * 0.11
    for i, d in enumerate(load_days):
        wos = d.get("workouts") or []
        if not wos:
            continue
        tags: list[tuple[str, str]] = []
        seen = set()
        for w in wos:
            lbl, kind = short_workout_tag(w)
            if (lbl, kind) not in seen:
                seen.add((lbl, kind))
                tags.append((lbl, kind))
        for idx, (lbl, kind) in enumerate(tags[:2]):
            y_badge = ribbon_base - idx * ribbon_step
            bg = kind_palette.get(kind, "#475569")
            ax.text(
                i, y_badge, lbl,
                ha="center", va="center",
                fontsize=6.6, fontweight="bold", color="#ffffff",
                bbox=dict(boxstyle="round,pad=0.22", facecolor=bg, edgecolor="none"),
                zorder=6,
            )

    fig.text(0.09, 0.935, "14-Day Workday Steps & Armory Gym Sessions (* = PR)", fontsize=10.5,
             fontweight="bold", color="#0f172a")
    leg2 = [
        mpatches.Patch(color="#6d28d9", label="Strength"),
        mpatches.Patch(color="#e11d48", label="AirBike Z5"),
        mpatches.Patch(color="#0284c7", label="Spin Z2"),
        mpatches.Patch(color="#f59e0b", label="≥14k Heavy Day"),
    ]
    fig.legend(handles=leg2, loc="upper left", bbox_to_anchor=(0.082, 0.90),
               ncol=4, frameon=False, fontsize=7.2, handlelength=1.1, columnspacing=1.0)
    fig.subplots_adjust(left=0.09, right=0.92, top=0.77, bottom=0.14)
    fig.savefig(c2_path, dpi=200)
    plt.close(fig)

    return c1_path, c2_path


def render_html(ctx: dict, chart1_src: str, chart2_src: str) -> str:
    ref_d = ctx["ref_date"]
    y_d = ctx["yesterday"]
    date_label = ref_d.strftime("%A, %b %d, %Y").replace(" 0", " ")
    y_label = y_d.strftime("%a %b %d").replace(" 0", " ")

    themes = {
        "GREEN": ("#065f46", "#10b981", "#ecfdf5", "GREEN · READY TO TRAIN"),
        "YELLOW": ("#92400e", "#f59e0b", "#fffbeb", "YELLOW · TRAIN SMART"),
        "RED": ("#991b1b", "#ef4444", "#fef2f2", "RED · RECOVER"),
    }
    hdr_bg, badge_bg, soft_bg, verdict_text = themes[ctx["verdict"]]

    # KPI 1: Sleep (Last Night or Latest Logged)
    sl = ctx["latest_sleep"] if ctx["has_recent_sleep"] else None
    if ctx["sleep_is_today"] and sl:
        sleep_title = "Sleep (Last Night)"
        sleep_main = fmt_hm(sl["actual_s"])
        parts = []
        if sl.get("efficiency") is not None:
            parts.append(f"{sl['efficiency']:.0f}% eff")
        if ctx["sleep_count"] >= 2 and ctx["avg3_sleep_h"] is not None:
            parts.append(f"3d avg {ctx['avg3_sleep_h']:.1f}h")
        elif sl.get("start_dt") and sl.get("end_dt"):
            t1 = sl["start_dt"].strftime("%I:%M").lstrip("0") + ("p" if sl["start_dt"].hour >= 12 else "a")
            t2 = sl["end_dt"].strftime("%I:%M").lstrip("0") + ("p" if sl["end_dt"].hour >= 12 else "a")
            parts.append(f"{t1}–{t2}")
        sleep_sub = " · ".join(parts) if parts else "Synced from Samsung Health"
        sleep_col = "#047857" if ctx["sleep_status"] == "green" else ("#b45309" if ctx["sleep_status"] == "yellow" else "#b91c1c")
    elif ctx["has_recent_sleep"] and sl and ctx["latest_sleep_date"]:
        sl_dlbl = datetime.strptime(ctx["latest_sleep_date"], "%Y-%m-%d").strftime("%b %d").replace(" 0", " ")
        sleep_title = f"Sleep ({sl_dlbl} · Latest)"
        sleep_main = fmt_hm(sl["actual_s"])
        parts = []
        if sl.get("efficiency") is not None:
            parts.append(f"{sl['efficiency']:.0f}% eff")
        if ctx["sleep_count"] >= 2 and ctx["avg3_sleep_h"] is not None:
            parts.append(f"3d avg {ctx['avg3_sleep_h']:.1f}h")
        elif sl.get("start_dt") and sl.get("end_dt"):
            t1 = sl["start_dt"].strftime("%I:%M").lstrip("0") + ("p" if sl["start_dt"].hour >= 12 else "a")
            t2 = sl["end_dt"].strftime("%I:%M").lstrip("0") + ("p" if sl["end_dt"].hour >= 12 else "a")
            parts.append(f"{t1}–{t2}")
        parts.append("Today syncing")
        sleep_sub = " · ".join(parts)
        sleep_col = "#047857" if ctx["sleep_status"] == "green" else ("#b45309" if ctx["sleep_status"] == "yellow" else "#b91c1c")
    elif ctx["watch_off_sleep"]:
        sleep_title = "Sleep (Watch Off)"
        sleep_main = "Not worn"
        sleep_sub = "Watch charged overnight · RHR via waking"
        sleep_col = "#64748b"
    else:
        sleep_title = "Sleep (Last Night)"
        sleep_main = "Pending"
        sleep_sub = "Waiting on morning Health Sync"
        sleep_col = "#64748b"

    # KPI 2: Sleeping or Waking RHR
    if ctx["latest_rhr_val"] is not None:
        is_sleep_rhr = ctx["rhr_mode"] == "sleep"
        rhr_title = "Sleeping RHR" if is_sleep_rhr else "Waking RHR"
        rhr_main = f"{ctx['latest_rhr_val']} bpm"
        rhr_d = datetime.strptime(ctx["latest_rhr_date"], "%Y-%m-%d").strftime("%b %d").replace(" 0", " ")
        sub_bits = []
        if is_sleep_rhr and ctx["latest_avg_sleep_hr"] is not None:
            sub_bits.append(f"Sleep avg {ctx['latest_avg_sleep_hr']}")
        elif not is_sleep_rhr:
            sub_bits.append("Waking floor")
        sub_bits.append(rhr_d)
        if ctx["rhr_status"] == "building":
            sub_bits.append(f"Base {ctx['rhr_sample_count']}/5")
            rhr_col = "#1d4ed8" if is_sleep_rhr else "#334155"
        else:
            sign = "+" if ctx["rhr_delta"] > 0 else ""
            sub_bits.append(f"{sign}{ctx['rhr_delta']:.1f} vs {ctx['rhr_baseline']:.0f}")
            base_col = "#1d4ed8" if is_sleep_rhr else "#334155"
            rhr_col = base_col if ctx["rhr_status"] == "green" else ("#b45309" if ctx["rhr_status"] == "yellow" else "#b91c1c")
        rhr_sub = " · ".join(sub_bits)
    else:
        rhr_title = "Sleeping RHR"
        rhr_main = "Building"
        rhr_sub = "Needs watch HR CSV"
        rhr_col = "#64748b"

    # KPI 3: Yesterday's Combined Load
    yr = ctx["yest_rec"]
    y_steps = yr.get("steps")
    load_main = f"{y_steps:,} steps" if y_steps is not None else "—"
    w_names = []
    for w in yr.get("workouts", []):
        st = w.get("strength") or {}
        if st.get("prs"):
            w_names.append(f"{w['name']} ({st['prs'][0]})")
        else:
            w_names.append(w["name"])
    load_bits = []
    if w_names:
        load_bits.append(" + ".join(w_names))
    if yr.get("workday_score") is not None:
        load_bits.append(f"Work {yr['workday_score']:.2f}×")
    load_sub = " · ".join(load_bits) if load_bits else f"{y_label} rest day"
    load_col = "#b45309" if ctx["high_stacked_load"] else "#0f172a"

    # KPI 4: Weight Trend
    wt = ctx["weight"]
    if wt["latest"]:
        wt_d, wt_v = wt["latest"]
        wt_main = f"{wt_v:.1f} lb"
        wt_dlbl = datetime.strptime(wt_d, "%Y-%m-%d").strftime("%b %d").replace(" 0", " ")
        if wt["avg7"] is not None and wt["avg30"] is not None:
            d_wt = round(wt["avg7"] - wt["avg30"], 1)
            sign = "+" if d_wt > 0 else ""
            if abs(d_wt) <= 0.5:
                wt_sub = f"Steady ({sign}{d_wt:.1f} lb vs 30d) · {wt_dlbl}"
            else:
                wt_sub = f"{sign}{d_wt:.1f} lb vs 30d avg · {wt_dlbl}"
        else:
            wt_sub = wt_dlbl
    else:
        wt_main = "—"
        wt_sub = "No recent weigh-in"

    # Bottom Compact Bullets (max 3 crisp signal lines)
    bullets: list[str] = []
    if yr.get("workouts"):
        for w in yr["workouts"]:
            if w["type"] == "WeightTraining":
                st = w.get("strength") or {}
                bits = [f"{w['duration_min']:.0f}m"]
                if st.get("sets"):
                    bits.append(f"{st['sets']} sets")
                if st.get("volume_lb"):
                    bits.append(f"{st['volume_lb']:,} lb")
                if w.get("rpe"):
                    bits.append(f"RPE {w['rpe']}/10")
                if st.get("prs"):
                    bits.append(f"PR: {', '.join(st['prs'])}")
                bullets.append(f"<strong>{y_label} Gym:</strong> {html.escape(w['name'])} ({' · '.join(bits)})")
            else:
                bits = [f"{w['duration_min']:.0f}m"]
                if w.get("avg_watts"):
                    bits.append(f"{w['avg_watts']}W avg / {w.get('np_watts') or '—'}W NP")
                if w.get("avg_hr"):
                    bits.append(f"HR {w['avg_hr']}/{w.get('max_hr') or '—'}")
                if w.get("rpe"):
                    bits.append(f"RPE {w['rpe']}/10")
                bullets.append(f"<strong>{y_label} Cardio:</strong> {html.escape(w['name'])} ({' · '.join(bits)})")
    else:
        bullets.append(f"<strong>{y_label} Activity:</strong> Non-gym day ({load_main}, workday avg {yr.get('work_avg_hr') or '—'} bpm).")

    if sl and ctx["latest_sleep_date"]:
        sl_dlbl = datetime.strptime(ctx["latest_sleep_date"], "%Y-%m-%d").strftime("%b %d").replace(" 0", " ")
        lbl = "Last Night Sleep" if ctx["sleep_is_today"] else f"{sl_dlbl} Sleep (Latest)"
        avg_bit = f" · 3d avg {ctx['avg3_sleep_h']:.1f}h" if ctx["sleep_count"] >= 2 and ctx["avg3_sleep_h"] is not None else ""
        if sl.get("source") == "csv":
            t_in = sl["start_dt"].strftime("%I:%M %p").lstrip("0")
            t_out = sl["end_dt"].strftime("%I:%M %p").lstrip("0")
            eff_bit = f" ({sl['efficiency']:.0f}% eff)" if sl.get("efficiency") is not None else ""
            bullets.append(
                f"<strong>{lbl}:</strong> {t_in} → {t_out} · {fmt_hm(sl['actual_s'])}{eff_bit} · "
                f"{fmt_hm(sl['awake_s'])} awake ({sl['awakenings_3m']} breaks ≥3m){avg_bit}"
            )
        else:
            bullets.append(f"<strong>{lbl}:</strong> {fmt_hm(sl['actual_s'])}{avg_bit}")
    elif ctx["avg3_sleep_h"] is not None:
        bullets.append(f"<strong>3-Night Sleep Avg:</strong> {ctx['avg3_sleep_h']:.1f}h/night")

    bullets_html = "".join(
        f'<li style="margin:4px 0;line-height:1.45;font-size:13px;color:#334155;">{b}</li>'
        for b in bullets[:4]
    )

    def kpi_card(label: str, value: str, sub: str, accent: str) -> str:
        return (
            f'<td width="50%" valign="top" style="padding:5px;">'
            f'<div style="background:#f8fafc;border:1px solid #e2e8f0;border-left:4px solid {accent};border-radius:8px;padding:10px 12px;">'
            f'<div style="font-size:10px;font-weight:700;letter-spacing:0.06em;text-transform:uppercase;color:#64748b;">{html.escape(label)}</div>'
            f'<div style="font-size:21px;font-weight:800;color:{accent};margin:3px 0 2px;line-height:1.15;">{html.escape(value)}</div>'
            f'<div style="font-size:11.5px;color:#475569;line-height:1.3;">{html.escape(sub)}</div>'
            f'</div>'
            f'</td>'
        )

    return f"""<!DOCTYPE html>
<html>
<head><meta name="viewport" content="width=device-width,initial-scale=1.0"></head>
<body style="margin:0;padding:12px;background:#e2e8f0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#0f172a;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:640px;margin:0 auto;background:#ffffff;border-radius:12px;overflow:hidden;border:1px solid #cbd5e1;">
    <!-- Traffic-Light Banner -->
    <tr>
      <td style="background:{hdr_bg};padding:16px 18px;color:#ffffff;">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
          <tr>
            <td style="vertical-align:middle;">
              <span style="display:inline-block;background:{badge_bg};color:#ffffff;font-size:11px;font-weight:800;letter-spacing:0.07em;padding:4px 10px;border-radius:999px;">{verdict_text}</span>
            </td>
            <td align="right" style="vertical-align:middle;font-size:12px;color:#e2e8f0;font-weight:600;">
              {html.escape(date_label)}
            </td>
          </tr>
        </table>
        <div style="margin-top:10px;font-size:14.5px;line-height:1.45;font-weight:600;color:#ffffff;">
          {html.escape(ctx["directive"])}
        </div>
      </td>
    </tr>

    <!-- 2x2 KPI Grid -->
    <tr>
      <td style="padding:12px 11px 4px;">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
          <tr>
            {kpi_card(sleep_title, sleep_main, sleep_sub, sleep_col)}
            {kpi_card(rhr_title, rhr_main, rhr_sub, rhr_col)}
          </tr>
          <tr>
            {kpi_card(f"Load ({y_label})", load_main, load_sub, load_col)}
            {kpi_card("Weight Trend", wt_main, wt_sub, "#0f172a")}
          </tr>
        </table>
      </td>
    </tr>

    <!-- Chart 1 -->
    <tr>
      <td style="padding:6px 14px 4px;">
        <img src="{chart1_src}" alt="14-Day Sleep & Resting Heart Rate" style="display:block;width:100%;height:auto;border:1px solid #e2e8f0;border-radius:8px;">
      </td>
    </tr>

    <!-- Chart 2 -->
    <tr>
      <td style="padding:4px 14px 8px;">
        <img src="{chart2_src}" alt="14-Day Workday Steps & Gym Sessions" style="display:block;width:100%;height:auto;border:1px solid #e2e8f0;border-radius:8px;">
      </td>
    </tr>

    <!-- Actionable Takeaways + CTA -->
    <tr>
      <td style="padding:6px 16px 16px;">
        <div style="background:{soft_bg};border:1px solid #e2e8f0;border-radius:8px;padding:10px 14px;">
          <ul style="margin:0;padding-left:18px;">
            {bullets_html}
          </ul>
        </div>
        <div style="margin-top:12px;text-align:center;">
          <a href="https://intervals.icu" style="display:inline-block;background:#0f172a;color:#ffffff;text-decoration:none;font-weight:700;font-size:13px;padding:9px 18px;border-radius:8px;">Open Intervals.icu</a>
        </div>
      </td>
    </tr>
  </table>
</body>
</html>"""


def send_gmail_cid(subject: str, plain_body: str, html_body: str, c1: Path, c2: Path) -> None:
    cfg = wsb.load_email_config()
    gmail = cfg["gmail"]
    user = gmail["email"]
    pwd = gmail["app_password"]

    root = MIMEMultipart("related")
    root["From"] = f"Armory Fit Coach <{user}>"
    root["To"] = wsb.RECIPIENT_EMAIL
    root["Subject"] = subject

    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(plain_body, "plain", "utf-8"))
    alt.attach(MIMEText(html_body, "html", "utf-8"))
    root.attach(alt)

    for cid, img_path in (("chart_readiness", c1), ("chart_load", c2)):
        img = MIMEImage(img_path.read_bytes(), _subtype="png")
        img.add_header("Content-ID", f"<{cid}>")
        img.add_header("Content-Disposition", "inline", filename=img_path.name)
        root.attach(img)

    with smtplib.SMTP("smtp.gmail.com", 587, timeout=20) as server:
        server.starttls()
        server.login(user, pwd)
        server.sendmail(user, [wsb.RECIPIENT_EMAIL], root.as_string())


def send_ntfy_readiness(ctx: dict) -> None:
    emoji = {"GREEN": "🟢", "YELLOW": "🟡", "RED": "🔴"}[ctx["verdict"]]
    sl = ctx["latest_sleep"] if ctx["has_recent_sleep"] else None
    if ctx["sleep_is_today"] and sl:
        sl_txt = fmt_hm(sl["actual_s"])
    elif sl and ctx["latest_sleep_date"]:
        sl_dlbl = datetime.strptime(ctx["latest_sleep_date"], "%Y-%m-%d").strftime("%b %d").replace(" 0", " ")
        sl_txt = f"{fmt_hm(sl['actual_s'])} ({sl_dlbl})"
    elif ctx["watch_off_sleep"]:
        sl_txt = "Watch off"
    else:
        sl_txt = "Sleep pending"
    rhr_val = ctx["latest_rhr_val"]
    rhr_prefix = "RHR" if ctx["rhr_mode"] != "waking" else "Waking RHR"
    rhr_txt = f"{rhr_prefix} {rhr_val}" if rhr_val is not None else "RHR —"
    title = f"{emoji} Armory Readiness — {sl_txt} · {rhr_txt}"

    yr = ctx["yest_rec"]
    steps_txt = f"{yr['steps']:,} steps" if yr.get("steps") is not None else "—"
    w_txt = " + ".join(w["name"] for w in yr.get("workouts", []))
    yest_line = f"Yesterday: {steps_txt}" + (f" · {w_txt}" if w_txt else "")
    body = f"{ctx['directive']}\n{yest_line}"

    url = f"https://ntfy.sh/{wsb.NTFY_TOPIC}"
    headers = {
        "Title": title.encode("utf-8"),
        "Priority": "high" if ctx["verdict"] == "RED" else "default",
        "Tags": "heart,bar_chart",
        "Click": "https://mail.google.com/mail/u/0/#search/Armory+Readiness",
    }
    req = urllib.request.Request(url, data=body.encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=12) as resp:
        if resp.status != 200:
            raise RuntimeError(f"ntfy returned HTTP {resp.status}")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Daily Armory Fit Readiness & Load One-Pager")
    parser.add_argument("--date", default="", help="Override reference date (YYYY-MM-DD)")
    parser.add_argument("--sync-rhr", action="store_true", help="Sync yesterday's sleeping RHR before generating brief")
    parser.add_argument("--wait-sleep-mins", type=int, default=0, help="Wait up to N mins for today's sleep sync")
    parser.add_argument("--wait-until", default="", help="Poll until local wall-clock HH:MM (e.g. 10:00) for today's sleep")
    parser.add_argument("--poll-mins", type=int, default=15, help="Minutes between sleep sync checks while waiting")
    parser.add_argument("--preview-dir", default="", help="Write preview.html + PNG charts to this folder")
    parser.add_argument("--deliver", action="store_true", help="Send Gmail CID HTML + 1-line ntfy push")
    parser.add_argument("--dry-run", action="store_true", help="Compute and render without sending messages")
    args = parser.parse_args()

    ref_date = date.fromisoformat(args.date) if args.date else date.today()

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

    out_dir = (
        Path(args.preview_dir)
        if args.preview_dir
        else (Path(os.environ.get("TEMP", r"C:\Temp")) / "armory_daily_brief")
    )
    c1_path, c2_path = render_charts(ctx, out_dir)

    if args.preview_dir:
        preview_html = render_html(ctx, c1_path.name, c2_path.name)
        preview_file = out_dir / "preview.html"
        preview_file.write_text(preview_html, encoding="utf-8")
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
        sl_str = "Pending"
    rhr_val = ctx["latest_rhr_val"]
    rhr_prefix = "RHR" if ctx["rhr_mode"] != "waking" else "Waking RHR"
    rhr_lbl = "Sleeping RHR" if ctx["rhr_mode"] != "waking" else "Waking RHR"
    rhr_str = f"{rhr_val} bpm" if rhr_val is not None else "—"
    subject = f"Armory Readiness ({ref_date.strftime('%a %b %d').replace(' 0', ' ')}) — {ctx['verdict']} · {sl_str} · {rhr_prefix} {rhr_str}"
    plain_body = (
        f"{ctx['verdict']} — {ctx['directive']}\n"
        f"Sleep: {sl_str} | {rhr_lbl}: {rhr_str} | Yesterday steps: {ctx['yest_rec'].get('steps')}\n"
        f"Open Intervals.icu: https://intervals.icu\n"
    )
    email_html = render_html(ctx, "cid:chart_readiness", "cid:chart_load")

    print(f"Subject: {subject}")
    print(f"HTML bytes: {len(email_html.encode('utf-8'))} | Charts: {c1_path.stat().st_size}B, {c2_path.stat().st_size}B")

    if args.deliver and not args.dry_run:
        send_gmail_cid(subject, plain_body, email_html, c1_path, c2_path)
        print(f"[+] Sent CID visual email to {wsb.RECIPIENT_EMAIL}")
        send_ntfy_readiness(ctx)
        print(f"[+] Sent ntfy push to '{wsb.NTFY_TOPIC}'")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
