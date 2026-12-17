"""Armory Calendar data engine and interactive SPA served at `/calendar`."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import json
from pathlib import Path
import re
import threading
from typing import Any

KG_PER_LB = 0.45359237

WEEK_THEMES: dict[int, str] = {
    1: "~60% Ramp · Base & Joint Tolerance (No Impact)",
    2: "~65% Ramp · Aerobic Volume (Final No-Impact Week)",
    3: "~70% Ramp · First Galloway 30s/90s Intro",
    4: "~75% Ramp · 1:1 Galloway (1m/1m) · 1× Z5",
    5: "Disney Bridge Wk 1 · 2:1 Galloway (2m/1m) · 40m Long",
    6: "Disney Bridge Wk 2 (Peak) · 3:1 Galloway (3m/1m) · 48m Peak",
    7: "Taper & Dress Rehearsal · 4:1 Test · Drop Z5",
    8: "Disney 10K Race Day (Fri Jan 8)",
}

EQUIPMENT_LABEL: dict[str, str] = {
    "airbike": "AirBike",
    "spin": "Spin Bike",
    "treadmill": "Treadmill",
    "strength": "Strength",
    "ruck": "Ruck",
}

KIND_ORDER = ("strength", "cardio", "ruck")

_PHASE1_WEEKS: list[dict[str, Any]] = [
    {
        "w": 1,
        "pct": "~60%",
        "z5a": {
            "equipment": "airbike",
            "programId": "v5x3",
            "intervalsType": "VirtualRide",
            "name": "AirBike Z5 — Classic VO2 5×3",
            "description": "5m WU + 5x3m @ 55 RPM (228 W) / 2m easy. Chase HR ≥ 90%.",
            "seconds": 30 * 60,
        },
        "mid": [
            {
                "equipment": "spin",
                "programId": "spin-z2",
                "intervalsType": "VirtualRide",
                "name": "Spin Bike Z2 (45m)",
                "description": "Zone 2 Spin: 45m @ 128-130 W (82-88 RPM, HR 122-132 bpm). No impact.",
                "seconds": 45 * 60,
            }
        ],
        "z5b": [
            {
                "equipment": "airbike",
                "programId": "b6030",
                "intervalsType": "VirtualRide",
                "name": "AirBike Z5 — Billat 60/30",
                "description": "2x8x(60s @ 56 RPM / 30s float @ 40 RPM). Or 11.5m Z5 Snack.",
                "seconds": 33 * 60,
            }
        ],
    },
    {
        "w": 2,
        "pct": "~65%",
        "z5a": {
            "equipment": "airbike",
            "programId": "n4x4",
            "intervalsType": "VirtualRide",
            "name": "AirBike Z5 — Norwegian 4×4",
            "description": "5m WU + 4x4m @ 54 RPM (218 W) / 3m easy. Chase HR ≥ 90%.",
            "seconds": 33 * 60,
        },
        "mid": [
            {
                "equipment": "spin",
                "programId": "spin-z2",
                "intervalsType": "VirtualRide",
                "name": "Spin Bike Z2 (45m)",
                "description": "Zone 2 Spin: 45m @ 128-130 W (82-88 RPM, HR 122-132 bpm). Final no-impact week.",
                "seconds": 45 * 60,
            }
        ],
        "z5b": [
            {
                "equipment": "airbike",
                "programId": "v5x3",
                "intervalsType": "VirtualRide",
                "name": "AirBike Z5 — Classic VO2 5×3",
                "description": "5m WU + 5x3m @ 55 RPM (228 W) / 2m easy. Or 10.5m express Z5 snack.",
                "seconds": 30 * 60,
            }
        ],
    },
    {
        "w": 3,
        "pct": "~70%",
        "z5a": {
            "equipment": "airbike",
            "programId": "n4x4",
            "intervalsType": "VirtualRide",
            "name": "AirBike Z5 — Norwegian 4×4",
            "description": "5m WU + 4x4m @ 54 RPM (218 W) / 3m easy. Chase HR ≥ 90%.",
            "seconds": 33 * 60,
        },
        "mid": [
            {
                "equipment": "treadmill",
                "programId": "tread-galloway-30-90",
                "intervalsType": "VirtualRun",
                "name": "Treadmill Galloway 30s/90s (20m)",
                "description": "FIRST GALLOWAY: 30s easy jog / 90s walk x 8 @ 1.0% incline, 170-180 spm.",
                "seconds": 20 * 60,
            },
            {
                "equipment": "spin",
                "programId": "spin-z2-25",
                "intervalsType": "VirtualRide",
                "name": "Spin Bike Z2 (25m)",
                "description": "Zone 2 Spin Top-Off: 25m @ 128-130 W (82-88 RPM, HR 122-132 bpm).",
                "seconds": 25 * 60,
            },
        ],
        "z5b": [
            {
                "equipment": "airbike",
                "programId": "b6030",
                "intervalsType": "VirtualRide",
                "name": "AirBike Z5 — Billat 60/30",
                "description": "2x8x(60s @ 56 RPM / 30s float @ 40 RPM).",
                "seconds": 33 * 60,
            }
        ],
    },
]


def _ruck_slot() -> dict[str, Any]:
    return {
        "equipment": "strength",
        "programId": "ruck",
        "intervalsType": "Walk",
        "name": "Ruck",
        "description": "Weekly ruck. Set time or distance, pack weight and indoor/outdoor on the ruck screen.",
        "seconds": 30 * 60,
    }


def _strength_slot(week: int, day: int, label: str, desc: str, mins: int = 50) -> dict[str, Any]:
    return {
        "equipment": "strength",
        "intervalsType": "WeightTraining",
        "name": f"Strength Train — Wk {week} · Day {day} {label}",
        "description": desc,
        "seconds": mins * 60,
    }


def _z5_slot(program_id: str, label: str, desc: str, mins: int) -> dict[str, Any]:
    return {
        "equipment": "airbike",
        "programId": program_id,
        "intervalsType": "VirtualRide",
        "name": label,
        "description": desc,
        "seconds": mins * 60,
    }


def _run_slot(program_id: str, name: str, mins: int, desc: str) -> dict[str, Any]:
    return {
        "equipment": "treadmill",
        "programId": program_id,
        "intervalsType": "VirtualRun",
        "name": name,
        "description": desc,
        "seconds": mins * 60,
    }


def build_phase1_plan() -> dict[str, Any]:
    steps: list[dict[str, Any]] = []

    def _push(week: int, day: int, title: str, slots: list[dict[str, Any]]) -> None:
        steps.append({
            "index": len(steps),
            "week": week,
            "day": day,
            "title": title,
            "slots": slots,
        })

    for cfg in _PHASE1_WEEKS:
        w = int(cfg["w"])
        pct = str(cfg["pct"])
        _push(
            w, 1, f"Wk {w} · Day 1 — Lower 1 (Squat + Smith RDL)",
            [_strength_slot(w, 1, "Lower 1", f"Low Bar Squat · Smith RDL · Calf Raise / Cable Crunch ({pct} ramp).", 55)],
        )
        _push(
            w, 2, f"Wk {w} · Day 2 — Upper 1 + Z5 #1",
            [
                _strength_slot(w, 2, "Upper 1", f"Triceps Iso Primer · Bench / Smith Row · DB OHP / Pull-Up · Lat Raise / Pushdown ({pct}).", 45),
                dict(cfg["z5a"]),
            ],
        )
        _push(
            w, 3, f"Wk {w} · Day 3 — {'Zone 2 Base' if w < 3 else 'Galloway + Zone 2'}",
            [dict(s) for s in cfg["mid"]],
        )
        _push(
            w, 4, f"Wk {w} · Day 4 — Lower 2 (Deadlift + Split Squat)",
            [_strength_slot(w, 4, "Lower 2", f"Deadlift · DB Bulgarian Split Squat · Calf Raise / Cable Crunch ({pct}).", 55)],
        )
        _push(
            w, 5, f"Wk {w} · Day 5 — Upper 2",
            [_strength_slot(w, 5, "Upper 2", f"Triceps Iso Primer · Smith OHP / Lat Pulldown · Chest Fly / DB Row · Rear Delt / Curl ({pct}).", 45)],
        )
        _push(
            w, 6, f"Wk {w} · Day 6 — Z5 #2 + Ruck" if w < 3 else f"Wk {w} · Day 6 — Z5 #2",
            [dict(s) for s in cfg["z5b"]] + ([_ruck_slot()] if w < 3 else []),
        )

    # Week 4 (Steps 18–23): 1:1 Galloway (1m/1m), Spin Z2 & Rucks dropped, Z5 1×/wk
    _push(4, 1, "Wk 4 · Day 1 — Lower 1 + Galloway 1:1 (20m)", [
        _strength_slot(4, 1, "Lower 1", "Low Bar Squat · Smith RDL · Calf Raise / Cable Crunch (~75% ramp · crisp RPE 7-8).", 55),
        _run_slot("tread-galloway-1-1-20", "Galloway 1:1 (20m)", 20, "1:1 intro · 8 × (1:00 jog @ 5.5 mph / 1:00 walk @ 3.3 mph)."),
    ])
    _push(4, 2, "Wk 4 · Day 2 — Upper 1", [
        _strength_slot(4, 2, "Upper 1", "Triceps Iso Primer · Bench / Smith Row · DB OHP / Pull-Up · Lat Raise / Pushdown (~75%).", 45),
    ])
    _push(4, 3, "Wk 4 · Day 3 — Galloway 1:1 Long (28m)", [
        _run_slot("tread-galloway-1-1-28", "Galloway 1:1 (28m)", 28, "1:1 long · 12 × (1:00 jog @ 5.5 mph / 1:00 walk @ 3.3 mph)."),
    ])
    _push(4, 4, "Wk 4 · Day 4 — Lower 2 (Deadlift + Split Squat)", [
        _strength_slot(4, 4, "Lower 2", "Deadlift · DB Bulgarian Split Squat · Calf Raise / Cable Crunch (~75% · crisp RPE 7-8).", 55),
    ])
    _push(4, 5, "Wk 4 · Day 5 — Upper 2 + Galloway 1:1 (25m)", [
        _strength_slot(4, 5, "Upper 2", "Triceps Iso Primer · Smith OHP / Lat Pulldown · Chest Fly / DB Row · Rear Delt / Curl (~75%).", 45),
        _run_slot("tread-galloway-1-1-25", "Galloway 1:1 (25m)", 25, "1:1 consolidation · 10 × (1:00 jog @ 5.5 mph / 1:00 walk @ 3.3 mph)."),
    ])
    _push(4, 6, "Wk 4 · Day 6 — Z5 (Classic VO2 5×3)", [
        _z5_slot("v5x3", "AirBike Z5 — Classic VO2 5×3", "5m WU + 5x3m @ 58 RPM / 2m easy. Weekly VO2 stimulus.", 30),
    ])

    # Week 5 (Steps 24–29): Disney Bridge Wk 1 — 2:1 Galloway (2m/1m), 40m Long
    _push(5, 1, "Wk 5 · Day 1 — Lower 1 + Galloway 2:1 (25m)", [
        _strength_slot(5, 1, "Lower 1", "Low Bar Squat · Smith RDL · Calf Raise / Cable Crunch (crisp RPE 7-8).", 55),
        _run_slot("tread-galloway-2-1-25", "Galloway 2:1 (25m)", 25, "2:1 intro · 7 × (2:00 jog @ 5.5 mph / 1:00 walk @ 3.3 mph)."),
    ])
    _push(5, 2, "Wk 5 · Day 2 — Upper 1", [
        _strength_slot(5, 2, "Upper 1", "Triceps Iso Primer · Bench / Smith Row · DB OHP / Pull-Up · Lat Raise / Pushdown.", 45),
    ])
    _push(5, 3, "Wk 5 · Day 3 — Galloway 2:1 Long (40m)", [
        _run_slot("tread-galloway-2-1-40", "Galloway 2:1 Long (40m)", 40, "2:1 long run · 12 × (2:00 jog @ 5.5 mph / 1:00 walk @ 3.3 mph)."),
    ])
    _push(5, 4, "Wk 5 · Day 4 — Lower 2 (Deadlift + Split Squat)", [
        _strength_slot(5, 4, "Lower 2", "Deadlift · DB Bulgarian Split Squat · Calf Raise / Cable Crunch (crisp RPE 7-8).", 55),
    ])
    _push(5, 5, "Wk 5 · Day 5 — Upper 2 + Galloway 2:1 (30m)", [
        _strength_slot(5, 5, "Upper 2", "Triceps Iso Primer · Smith OHP / Lat Pulldown · Chest Fly / DB Row · Rear Delt / Curl.", 45),
        _run_slot("tread-galloway-2-1-30", "Galloway 2:1 (30m)", 30, "2:1 consolidation · 9 × (2:00 jog @ 5.5 mph / 1:00 walk @ 3.3 mph)."),
    ])
    _push(5, 6, "Wk 5 · Day 6 — Z5 (Norwegian 4×4)", [
        _z5_slot("n4x4", "AirBike Z5 — Norwegian 4×4", "5m WU + 4x4m @ 58 RPM / 3m easy. Weekly VO2 stimulus.", 33),
    ])

    # Week 6 (Steps 30–35): Disney Bridge Wk 2 (Peak) — 3:1 Galloway (3m/1m), 48m Peak
    _push(6, 1, "Wk 6 · Day 1 — Lower 1 + Galloway 3:1 (25m)", [
        _strength_slot(6, 1, "Lower 1", "Low Bar Squat · Smith RDL · Calf Raise / Cable Crunch (crisp RPE 7-8).", 55),
        _run_slot("tread-galloway-3-1-25", "Galloway 3:1 (25m)", 25, "3:1 intro · 5 × (3:00 jog @ 5.5 mph / 1:00 walk @ 3.3 mph)."),
    ])
    _push(6, 2, "Wk 6 · Day 2 — Upper 1", [
        _strength_slot(6, 2, "Upper 1", "Triceps Iso Primer · Bench / Smith Row · DB OHP / Pull-Up · Lat Raise / Pushdown.", 45),
    ])
    _push(6, 3, "Wk 6 · Day 3 — Galloway 3:1 Peak (48m)", [
        _run_slot("tread-galloway-3-1-48", "Galloway 3:1 Peak (48m)", 48, "Peak long run · 11 × (3:00 jog @ 5.5 mph / 1:00 walk @ 3.3 mph)."),
    ])
    _push(6, 4, "Wk 6 · Day 4 — Lower 2 (Deadlift + Split Squat)", [
        _strength_slot(6, 4, "Lower 2", "Deadlift · DB Bulgarian Split Squat · Calf Raise / Cable Crunch (crisp RPE 7-8).", 55),
    ])
    _push(6, 5, "Wk 6 · Day 5 — Upper 2 + Galloway 3:1 (30m)", [
        _strength_slot(6, 5, "Upper 2", "Triceps Iso Primer · Smith OHP / Lat Pulldown · Chest Fly / DB Row · Rear Delt / Curl.", 45),
        _run_slot("tread-galloway-3-1-30", "Galloway 3:1 (30m)", 30, "3:1 consolidation · 6 × (3:00 jog @ 5.5 mph / 1:00 walk @ 3.3 mph)."),
    ])
    _push(6, 6, "Wk 6 · Day 6 — Z5 (Classic VO2 5×3)", [
        _z5_slot("v5x3", "AirBike Z5 — Classic VO2 5×3", "5m WU + 5x3m @ 58 RPM / 2m easy. Final pre-race VO2 stimulus.", 30),
    ])

    # Week 7 (Steps 36–41): Taper & Dress Rehearsal — 4:1 Test, Drop Z5, Crisp Lower
    _push(7, 1, "Wk 7 · Day 1 — Lower 1 (Taper) + Galloway 4:1 Test (25m)", [
        _strength_slot(7, 1, "Lower 1", "Taper · Low Bar Squat · Smith RDL · Calf Raise / Cable Crunch (2-3 crisp sets @ RPE 7).", 45),
        _run_slot("tread-galloway-4-1-25", "Galloway 4:1 Test (25m)", 25, "4:1 test · 4 × (4:00 jog @ 5.5 mph / 1:00 walk @ 3.3 mph)."),
    ])
    _push(7, 2, "Wk 7 · Day 2 — Upper 1", [
        _strength_slot(7, 2, "Upper 1", "Triceps Iso Primer · Bench / Smith Row · DB OHP / Pull-Up · Lat Raise / Pushdown.", 45),
    ])
    _push(7, 3, "Wk 7 · Day 3 — Galloway 4:1 Dress Rehearsal (35m)", [
        _run_slot("tread-galloway-4-1-35", "Galloway 4:1 Dress (35m)", 35, "Dress rehearsal · 6 × (4:00 jog @ 5.5 mph / 1:00 walk @ 3.3 mph)."),
    ])
    _push(7, 4, "Wk 7 · Day 4 — Lower 2 (Taper)", [
        _strength_slot(7, 4, "Lower 2", "Taper · Deadlift · DB Bulgarian Split Squat · Calf Raise / Cable Crunch (2 crisp sets @ RPE 7).", 40),
    ])
    _push(7, 5, "Wk 7 · Day 5 — Upper 2", [
        _strength_slot(7, 5, "Upper 2", "Triceps Iso Primer · Smith OHP / Lat Pulldown · Chest Fly / DB Row · Rear Delt / Curl.", 45),
    ])
    _push(7, 6, "Wk 7 · Day 6 — Galloway 3:1 Shakeout (20m)", [
        _run_slot("tread-galloway-3-1-20", "Galloway 3:1 Shakeout (20m)", 20, "Race-week shakeout · 4 × (3:00 jog @ 5.5 mph / 1:00 walk @ 3.3 mph)."),
    ])

    # Week 8 (Steps 42–43): Race Eve & Disney 10K
    _push(8, 1, "Wk 8 · Day 1 — Pre-Race Walk / Shakeout (15m)", [
        _run_slot("tread-free", "Free Run / Walk (15m)", 15, "Easy 15m leg flush / walk before Disney 10K."),
    ])
    _push(8, 2, "Wk 8 · Day 2 — Disney 10K Race Day (6.2 mi)", [
        _run_slot("tread-disney-10k", "Disney 10K Race (4:1)", 74, "Race day 6.2 mi · Switch Source Pill to Outdoor GPS (3:1 or 4:1 per feel)."),
    ])

    return {
        "id": "phase1",
        "title": "Armory Hybrid: Phase 1 → Disney 10K",
        "steps": steps,
    }


PHASE1_PLAN = build_phase1_plan()


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


_LIB_CACHE: dict[str, dict[str, dict[str, str]]] = {}
_LIB_LOCK = threading.Lock()


def load_exercise_library(repo_root: Path | None = None) -> dict[str, dict[str, str]]:
    """Parse `RAW` from `src/lifts/library.ts` into `{slug: {id, name, equip, type}}`."""
    candidates: list[Path] = []
    if repo_root is not None:
        candidates.append(Path(repo_root) / "src" / "lifts" / "library.ts")
    candidates.append(Path(__file__).resolve().parents[2] / "src" / "lifts" / "library.ts")
    lib_path: Path | None = None
    for cand in candidates:
        if cand.is_file():
            lib_path = cand.resolve()
            break
    if lib_path is None:
        return {}
    cache_key = str(lib_path)
    with _LIB_LOCK:
        cached = _LIB_CACHE.get(cache_key)
        if cached is not None:
            return dict(cached)
    text = lib_path.read_text(encoding="utf-8")
    m = re.search(r"const\s+RAW\s*=\s*`([\s\S]*?)`;", text)
    if not m:
        return {}
    type_map = {"w": "weight", "b": "bodyweight", "t": "time"}
    out: dict[str, dict[str, str]] = {}
    for line in m.group(1).splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        parts = s.split("|")
        if len(parts) < 3:
            continue
        name = parts[0].strip()
        equip = parts[1].strip()
        tp = type_map.get(parts[2].strip(), "weight")
        ex_id = _slugify(name)
        out[ex_id] = {"id": ex_id, "name": name, "equip": equip, "type": tp}
    with _LIB_LOCK:
        _LIB_CACHE[cache_key] = out
    return dict(out)


def modality_of(item: dict[str, Any]) -> str:
    if str(item.get("programId") or "") == "ruck":
        return "ruck"
    return str(item.get("equipment") or "strength")


def cal_kind_of(modality: str) -> str:
    if modality == "strength":
        return "strength"
    if modality == "ruck":
        return "ruck"
    return "cardio"


def slot_key(step_index: int, slot_index: int) -> str:
    return f"{step_index}:{slot_index}"


def day_of_week(ymd: str) -> int:
    """Local day of week matching JS Date.getDay(): 0 = Sun .. 6 = Sat."""
    dt = date.fromisoformat(ymd)
    return (dt.weekday() + 1) % 7


def shift_ymd(ymd: str, delta_days: int) -> str:
    dt = date.fromisoformat(ymd) + timedelta(days=delta_days)
    return dt.isoformat()


def next_training_date(ymd: str, rest_day: int | None) -> str:
    if rest_day is not None and day_of_week(ymd) == rest_day:
        return shift_ymd(ymd, 1)
    return ymd


def apply_plan_overrides(plan: dict[str, Any], overrides: dict[Any, Any] | None) -> dict[str, Any]:
    if not isinstance(overrides, dict) or not overrides:
        return plan
    norm_ov: dict[str, Any] = {str(k): v for k, v in overrides.items() if isinstance(v, dict)}
    changed = False
    new_steps: list[dict[str, Any]] = []
    for st in plan["steps"]:
        ov = norm_ov.get(str(st["index"]))
        if not ov or not isinstance(ov.get("slots"), list) or not ov["slots"]:
            new_steps.append(st)
            continue
        changed = True
        updated = dict(st)
        title = ov.get("title")
        if isinstance(title, str) and title.strip():
            updated["title"] = title.strip()
        updated["slots"] = [dict(sl) for sl in ov["slots"] if isinstance(sl, dict)]
        new_steps.append(updated)
    if not changed:
        return plan
    return {**plan, "steps": new_steps}


def _infer_slot_done_date(
    queue: dict[str, Any],
    step_index: int,
    slot_index: int,
    fallback: str,
) -> str:
    completed_slot_dates = queue.get("completedSlotDates") or {}
    if isinstance(completed_slot_dates, dict):
        direct = completed_slot_dates.get(str(slot_index)) or completed_slot_dates.get(slot_index)
        if direct:
            return str(direct)
    k = slot_key(step_index, slot_index)
    done_early = queue.get("doneEarly") or {}
    if isinstance(done_early, dict) and done_early.get(k):
        return str(done_early[k])
    for ev in reversed(queue.get("scheduleLog") or []):
        if (
            isinstance(ev, dict)
            and ev.get("planSlot") == k
            and ev.get("action") in ("completed", "done_early")
            and ev.get("ymd")
        ):
            return str(ev["ymd"])
    return fallback


def project_plan(
    plan: dict[str, Any],
    queue: dict[str, Any],
    today: str,
    rest_day: int | None,
) -> list[dict[str, Any]]:
    """Python port of `projectPlan()` from `src/domain/plan.ts`."""
    steps = plan.get("steps") or []
    step_index = int(queue.get("stepIndex") or 0)
    completed_slots = {int(x) for x in (queue.get("completedSlots") or [])}
    staged_date = queue.get("stagedDate")
    slot_dates_ov = {str(k): str(v) for k, v in (queue.get("slotDates") or {}).items() if v}
    done_early = {str(k): str(v) for k, v in (queue.get("doneEarly") or {}).items() if v}
    step_dates = {str(k): str(v) for k, v in (queue.get("stepDates") or {}).items() if v}
    skipped_slots = {str(k): str(v) for k, v in (queue.get("skippedSlots") or {}).items() if v}
    removed_slots = {str(k): str(v) for k, v in (queue.get("removedSlots") or {}).items() if v}
    carry_map: dict[str, str] = {}
    for c in queue.get("carryOver") or []:
        if isinstance(c, dict) and c.get("planSlot") and c.get("date"):
            carry_map[str(c["planSlot"])] = str(c["date"])

    out: list[dict[str, Any]] = []
    cursor: str | None = None

    for i, step in enumerate(steps):
        slots = step.get("slots") or []
        if i < step_index:
            s_states: list[str] = []
            s_dates: list[str | None] = []
            for si in range(len(slots)):
                k = slot_key(i, si)
                if k in removed_slots:
                    s_states.append("removed")
                    s_dates.append(removed_slots[k])
                elif k in skipped_slots:
                    s_states.append("skipped")
                    s_dates.append(skipped_slots[k])
                elif k in carry_map:
                    s_states.append("pending")
                    s_dates.append(carry_map[k])
                else:
                    s_states.append("done")
                    s_dates.append(done_early.get(k) or step_dates.get(str(i)))
            d = step_dates.get(str(i)) or next((x for x in s_dates if x), None)
            if all(st == "removed" for st in s_states):
                status = "removed"
            elif all(st in ("skipped", "removed") for st in s_states):
                status = "skipped"
            else:
                status = "done"
            out.append({
                "step": step,
                "status": status,
                "date": d,
                "slotDone": [st == "done" for st in s_states],
                "slotStates": s_states,
                "slotDates": s_dates,
            })
            continue

        if i == step_index:
            s_states = []
            for si in range(len(slots)):
                k = slot_key(i, si)
                if k in removed_slots:
                    s_states.append("removed")
                elif k in skipped_slots:
                    s_states.append("skipped")
                elif si in completed_slots or k in done_early:
                    s_states.append("done")
                else:
                    s_states.append("pending")
            base_date = staged_date if isinstance(staged_date, str) and staged_date > today else today
            s_dates = []
            for si in range(len(slots)):
                k = slot_key(i, si)
                if k in carry_map:
                    s_dates.append(carry_map[k])
                elif k in removed_slots:
                    s_dates.append(removed_slots[k])
                elif k in skipped_slots:
                    s_dates.append(skipped_slots[k])
                elif k in done_early:
                    s_dates.append(done_early[k])
                elif s_states[si] == "done":
                    s_dates.append(_infer_slot_done_date(queue, i, si, today))
                else:
                    ov = slot_dates_ov.get(str(si))
                    s_dates.append(ov if ov and ov > base_date else base_date)
            pending_dates = sorted(
                s_dates[si]
                for si in range(len(slots))
                if s_states[si] == "pending" and slot_key(i, si) not in carry_map and s_dates[si]
            )
            step_date = pending_dates[0] if pending_dates else base_date
            cursor = pending_dates[-1] if pending_dates else base_date
            out.append({
                "step": step,
                "status": "current",
                "date": step_date,
                "slotDone": [st == "done" for st in s_states],
                "slotStates": s_states,
                "slotDates": s_dates,
            })
            continue

        s_states = []
        resolved_dates: list[str | None] = []
        for si in range(len(slots)):
            k = slot_key(i, si)
            if k in removed_slots:
                s_states.append("removed")
            elif k in skipped_slots:
                s_states.append("skipped")
            elif k in done_early:
                s_states.append("done")
            else:
                s_states.append("pending")
            resolved_dates.append(removed_slots.get(k) or skipped_slots.get(k) or done_early.get(k))

        if all(st != "pending" for st in s_states):
            valid_dates = sorted(d for d in resolved_dates if d)
            latest = valid_dates[-1] if valid_dates else None
            if all(st == "removed" for st in s_states):
                status = "removed"
            elif any(st == "done" for st in s_states):
                status = "early"
            else:
                status = "skipped"
            out.append({
                "step": step,
                "status": status,
                "date": latest,
                "slotDone": [st == "done" for st in s_states],
                "slotStates": s_states,
                "slotDates": resolved_dates,
            })
            continue

        cursor = (
            next_training_date(shift_ymd(today, 1), rest_day)
            if cursor is None
            else next_training_date(shift_ymd(cursor, 1), rest_day)
        )
        s_dates = [
            carry_map.get(slot_key(i, si)) or resolved_dates[si] or cursor
            for si in range(len(slots))
        ]
        out.append({
            "step": step,
            "status": "upcoming",
            "date": cursor,
            "slotDone": [st == "done" for st in s_states],
            "slotStates": s_states,
            "slotDates": s_dates,
        })

    return out


def superset_labels(exs: list[dict[str, Any]]) -> list[str]:
    out: list[str] = []
    group = 0
    i = 0
    n = len(exs)
    while i < n:
        group += 1
        j = i
        while bool(exs[j].get("ss")) and j + 1 < n:
            j += 1
        if j == i:
            out.append(str(group))
        else:
            for k in range(i, j + 1):
                out.append(f"{group}{chr(65 + k - i)}")
        i = j + 1
    return out


def _fmt_num(n: float) -> str:
    rounded = round(float(n), 1)
    if abs(rounded - round(rounded)) < 0.05:
        return str(int(round(rounded)))
    return f"{rounded:.1f}"


def _to_display(w_kg: float | int | None, unit: str) -> float:
    if not w_kg:
        return 0.0
    if unit == "kg":
        return float(w_kg)
    return float(w_kg) / KG_PER_LB


def _set_text(s: dict[str, Any], ex_type: str, unit: str) -> str:
    w = _to_display(s.get("w"), unit)
    r = s.get("r")
    r_num = int(round(r)) if isinstance(r, (int, float)) else 0
    if ex_type == "time":
        return f"{r_num}s @ {_fmt_num(w)}" if w else f"{r_num}s"
    if ex_type == "bodyweight":
        return f"+{_fmt_num(w)}×{r_num}" if w else f"BW×{r_num}"
    return f"{_fmt_num(w)}×{r_num}"


def condense_sets(ex_entry: dict[str, Any], ex_meta: dict[str, str], unit: str) -> str:
    working = [
        s for s in (ex_entry.get("sets") or [])
        if isinstance(s, dict) and s.get("done") and s.get("kind") != "w"
    ]
    if not working:
        return ""
    ex_type = ex_meta.get("type", "weight")
    first = working[0]
    if all((s.get("w") or 0) == (first.get("w") or 0) and s.get("r") == first.get("r") for s in working):
        load = _to_display(first.get("w"), unit)
        r_num = int(round(first.get("r") or 0))
        if ex_type == "time":
            return f"{len(working)}×{r_num}s" + (f" @ {_fmt_num(load)} {unit}" if load else "")
        if ex_type == "bodyweight":
            return f"{len(working)}×{r_num}" + (f" @ +{_fmt_num(load)} {unit}" if load else " BW")
        return f"{len(working)}×{r_num} @ {_fmt_num(load)} {unit}"
    joined = " · ".join(_set_text(s, ex_type, unit) for s in working)
    if ex_type == "weight":
        return f"{joined} {unit}"
    return joined


def _match_routine_by_title(title: str, routines: list[dict[str, Any]]) -> dict[str, Any] | None:
    low = title.strip().lower()
    best: dict[str, Any] | None = None
    best_len = 0
    for r in routines:
        rname = str(r.get("name") or "").strip().lower()
        if rname and rname in low and len(rname) > best_len:
            best = r
            best_len = len(rname)
    return best


def _resolve_rx_line(item: dict[str, Any], ex_meta: dict[str, str], unit: str) -> str:
    """Pure Rx roadmap line (RPE / % / lb × reps only — zero RIR or form cues)."""
    rx = item.get("rx")
    sets_n = max(1, int(item.get("sets") or (len(rx.get("setsRx") or []) if isinstance(rx, dict) else 0) or 3))
    ex_type = ex_meta.get("type", "weight")
    if not isinstance(rx, dict):
        if ex_type == "time":
            return f"{sets_n} × 45s"
        return f"{sets_n} × 8–12"

    raw_rpe = str(rx.get("rpe") or "").strip()
    if raw_rpe:
        rpe_str = re.sub(r"^rpe", "RPE", raw_rpe, flags=re.I) if re.match(r"^RPE\b", raw_rpe, re.I) else f"RPE {raw_rpe}"
    else:
        rpe_str = ""

    sets_rx = rx.get("setsRx")
    if isinstance(sets_rx, list) and sets_rx:
        specs: list[str] = []
        loads: list[str] = []
        reps_list: list[int] = []
        pcts: list[Any] = []
        for sp in sets_rx:
            if not isinstance(sp, dict):
                continue
            r_val = sp.get("reps") or rx.get("reps") or 8
            r_int = int(r_val) if isinstance(r_val, (int, float)) else 8
            reps_list.append(r_int)
            w_str = ""
            if sp.get("loadKg") is not None:
                w_str = _fmt_num(_to_display(sp["loadKg"], unit))
            elif sp.get("loadLb") is not None:
                w_str = _fmt_num(float(sp["loadLb"]) if unit == "lb" else float(sp["loadLb"]) * KG_PER_LB)
            if w_str:
                loads.append(w_str)
                specs.append(f"{w_str}×{r_int}")
            if sp.get("pct") is not None:
                pcts.append(sp["pct"])
        if len(specs) == len(sets_rx):
            if len(set(loads)) == 1 and len(set(reps_list)) == 1:
                line = f"{len(specs)} × {reps_list[0]} @ {loads[0]} {unit}"
            else:
                line = f"{' · '.join(specs)} {unit}"
            return f"{line} · {rpe_str}" if rpe_str else line
        if pcts:
            pct_lbl = f"{pcts[0]}%" if len(set(pcts)) == 1 else "/".join(str(p) for p in pcts) + "%"
            rep_part = str(reps_list[0]) if len(set(reps_list)) == 1 else "/".join(str(r) for r in reps_list)
            line = f"{len(sets_rx)} × {rep_part} @ {pct_lbl}"
            return f"{line} · {rpe_str}" if rpe_str else line

    reps_raw = rx.get("reps")
    if ex_type == "time":
        rep_txt = f"{int(reps_raw)}s" if isinstance(reps_raw, (int, float)) else re.sub(r"\s*hold$", "", str(reps_raw or "45s"), flags=re.I).strip()
    elif reps_raw is not None:
        rep_txt = str(int(reps_raw)) if isinstance(reps_raw, (int, float)) else re.sub(r"\s*(?:reps?|/\s*leg|/\s*side)$", "", str(reps_raw), flags=re.I).strip()
    else:
        rep_txt = "8–12"

    load_val: float | None = None
    if rx.get("loadKg") is not None:
        load_val = _to_display(rx["loadKg"], unit)
    elif rx.get("loadLb") is not None:
        load_val = float(rx["loadLb"]) if unit == "lb" else float(rx["loadLb"]) * KG_PER_LB
    if load_val is not None:
        line = f"{sets_n} × {rep_txt} @ {_fmt_num(load_val)} {unit}"
        return f"{line} · {rpe_str}" if rpe_str else line
    if rx.get("pct") is not None:
        line = f"{sets_n} × {rep_txt} @ {rx['pct']}%"
        return f"{line} · {rpe_str}" if rpe_str else line
    line = f"{sets_n} × {rep_txt}"
    return f"{line} · {rpe_str}" if rpe_str else line


def _fallback_ex_name(ex_id: str) -> str:
    return " ".join(w.capitalize() for w in ex_id.replace("_", "-").split("-") if w)


class ArmoryCalendarStore:
    """Thread-safe reader/projector for Armory Fit Drive backups + live Pixel overlay."""

    def __init__(self, backup_dir: Path | str, repo_root: Path | str | None = None) -> None:
        self.backup_dir = Path(backup_dir)
        self.repo_root = Path(repo_root) if repo_root is not None else None
        self._lock = threading.Lock()
        self._cached_sig: tuple[str, int, int] | None = None
        self._cached_backup: dict[str, Any] | None = None

    def _find_backup_file(self) -> Path | None:
        latest = self.backup_dir / "armory-fit-latest.json"
        if latest.is_file():
            return latest
        if not self.backup_dir.is_dir():
            return None
        cands = sorted(
            (p for p in self.backup_dir.glob("armory-fit-*.json") if p.is_file()),
            key=lambda p: p.stat().st_mtime_ns,
            reverse=True,
        )
        return cands[0] if cands else None

    def _load_backup(self) -> tuple[dict[str, Any] | None, Path | None, float | None]:
        path = self._find_backup_file()
        if path is None:
            return None, None, None
        try:
            st = path.stat()
        except OSError:
            return None, None, None
        sig = (str(path), int(st.st_mtime_ns), int(st.st_size))
        with self._lock:
            if self._cached_sig == sig and self._cached_backup is not None:
                return self._cached_backup, path, float(st.st_mtime)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None, path, float(st.st_mtime)
        if not isinstance(data, dict):
            return None, path, float(st.st_mtime)
        with self._lock:
            self._cached_sig = sig
            self._cached_backup = data
        return data, path, float(st.st_mtime)

    def get_state(
        self,
        *,
        today_ymd: str | None = None,
        live_wallboard: dict[str, Any] | str | None = None,
        remote_meta: dict[str, Any] | None = None,
        dvr_days: list[str] | None = None,
    ) -> dict[str, Any]:
        today = today_ymd or datetime.now().strftime("%Y-%m-%d")
        dvr_set = {str(d) for d in (dvr_days or []) if d}

        wb: dict[str, Any] = {}
        if isinstance(live_wallboard, str) and live_wallboard.strip():
            try:
                parsed = json.loads(live_wallboard)
                if isinstance(parsed, dict):
                    wb = parsed
            except Exception:
                wb = {}
        elif isinstance(live_wallboard, dict):
            wb = live_wallboard

        rmeta = dict(remote_meta or {})
        phone_connected = bool(rmeta.get("phoneConnected"))
        wb_mode = str(wb.get("mode") or "standby")
        active_title = ""
        active_summary = ""
        if wb_mode == "lift" and isinstance(wb.get("lift"), dict):
            lf = wb["lift"]
            active_title = str(lf.get("title") or "Strength Session")
            done_n = int(lf.get("setsDone") or 0)
            tot_n = int(lf.get("setsTotal") or 0)
            active_summary = f"{done_n}/{tot_n} sets" if tot_n else "In progress"
        elif wb_mode == "cardio" and isinstance(wb.get("cardio"), dict):
            cd = wb["cardio"]
            active_title = str(cd.get("programName") or cd.get("equipment") or "Cardio Session")
            w_val = int(round(float(cd.get("watts") or 0)))
            hr_val = int(round(float((wb.get("hr") or {}).get("bpm") or 0)))
            parts = [f"{w_val} W" if w_val > 0 else "", f"{hr_val} bpm" if hr_val > 0 else ""]
            active_summary = " · ".join(p for p in parts if p) or "In progress"

        backup, backup_path, backup_mtime = self._load_backup()
        if backup is None:
            return {
                "ok": True,
                "hasBackup": False,
                "today": today,
                "unit": "lb",
                "restDay": 0,
                "planId": PHASE1_PLAN["id"],
                "planTitle": PHASE1_PLAN["title"],
                "stepIndex": 0,
                "totalSteps": len(PHASE1_PLAN["steps"]),
                "currentWeek": 1,
                "weekThemes": WEEK_THEMES,
                "backupUpdatedMs": None,
                "backupUpdatedLabel": "",
                "backupFile": str(backup_path) if backup_path else "",
                "dvrDays": sorted(dvr_set),
                "live": {
                    "phoneConnected": phone_connected,
                    "mode": wb_mode,
                    "activeTitle": active_title,
                    "activeSummary": active_summary,
                },
                "days": {},
            }

        lift_settings = backup.get("liftSettings") if isinstance(backup.get("liftSettings"), dict) else {}
        unit = "kg" if str(lift_settings.get("unit") or "lb").lower() == "kg" else "lb"
        app_settings = backup.get("appSettings") if isinstance(backup.get("appSettings"), dict) else {}
        raw_rest = app_settings.get("restDay", 0)
        rest_day: int | None = int(raw_rest) if isinstance(raw_rest, (int, float)) else None
        queue = app_settings.get("queue") if isinstance(app_settings.get("queue"), dict) else {}
        overrides = app_settings.get("planStepOverrides") if isinstance(app_settings.get("planStepOverrides"), dict) else {}
        plan = apply_plan_overrides(PHASE1_PLAN, overrides)
        routines = [r for r in (backup.get("routines") or []) if isinstance(r, dict)]

        ex_map = load_exercise_library(self.repo_root)
        for row in backup.get("exercises") or []:
            if isinstance(row, dict) and row.get("id") and row.get("name"):
                ex_id = str(row["id"])
                ex_map[ex_id] = {
                    "id": ex_id,
                    "name": str(row["name"]),
                    "equip": str(row.get("equip") or "other"),
                    "type": str(row.get("type") or "weight"),
                }

        def _ex_meta(ex_id: str) -> dict[str, str]:
            return ex_map.get(ex_id) or {
                "id": ex_id,
                "name": _fallback_ex_name(ex_id),
                "equip": "other",
                "type": "weight",
            }

        days: dict[str, dict[str, Any]] = {}

        def _ensure_day(ymd: str) -> dict[str, Any]:
            entry = days.get(ymd)
            if entry is None:
                entry = {
                    "ymd": ymd,
                    "liftsDone": [],
                    "cardioDone": [],
                    "liveDone": [],
                    "planned": [],
                    "extras": [],
                    "externalDone": [],
                    "skipped": [],
                    "hasDvr": ymd in dvr_set,
                    "isRest": False,
                    "dots": [],
                }
                days[ymd] = entry
            return entry

        # 1. Completed Strength Sessions (chronological so latest_by_ex stays exact)
        latest_by_ex: dict[str, str] = {}
        raw_sessions = [
            s for s in (backup.get("sessions") or [])
            if isinstance(s, dict) and s.get("status") == "done" and s.get("startMs")
        ]
        raw_sessions.sort(key=lambda s: float(s.get("startMs") or 0))
        for sess in raw_sessions:
            start_ms = float(sess["startMs"])
            ymd = datetime.fromtimestamp(start_ms / 1000.0).strftime("%Y-%m-%d")
            end_ms = float(sess.get("endMs") or 0)
            dur_sec = max(0, int(round((end_ms - start_ms) / 1000.0))) if end_ms > start_ms else 0

            exs_raw = [e for e in (sess.get("exs") or []) if isinstance(e, dict)]
            labs = superset_labels(exs_raw)
            ex_summaries: list[dict[str, Any]] = []
            total_sets = 0
            total_vol_kg = 0.0
            clip_count = 0
            for idx, ex_ent in enumerate(exs_raw):
                ex_id = str(ex_ent.get("exId") or "")
                meta = _ex_meta(ex_id)
                working = [
                    st for st in (ex_ent.get("sets") or [])
                    if isinstance(st, dict) and st.get("done") and st.get("kind") != "w"
                ]
                for st in ex_ent.get("sets") or []:
                    if isinstance(st, dict) and isinstance(st.get("vids"), list):
                        clip_count += len(st["vids"])
                if not working:
                    continue
                total_sets += len(working)
                for st in working:
                    w_kg = float(st.get("w") or 0)
                    reps = float(st.get("r") or 0)
                    if meta["type"] != "time" and w_kg > 0 and reps > 0:
                        total_vol_kg += w_kg * reps
                summary = condense_sets(ex_ent, meta, unit)
                if summary:
                    latest_by_ex[ex_id] = summary
                ex_summaries.append({
                    "label": labs[idx],
                    "exId": ex_id,
                    "name": meta["name"],
                    "ss": bool(ex_ent.get("ss")),
                    "summary": summary or f"{len(working)} sets",
                })

            vol_disp = int(round(_to_display(total_vol_kg, unit)))
            rpe_val = sess.get("rpe")
            _ensure_day(ymd)["liftsDone"].append({
                "id": str(sess.get("id") or ""),
                "name": str(sess.get("name") or "Strength"),
                "planSlot": sess.get("planSlot"),
                "durationSec": dur_sec,
                "sets": total_sets,
                "volumeDisp": vol_disp,
                "unit": unit,
                "rpe": float(rpe_val) if isinstance(rpe_val, (int, float)) else None,
                "clipCount": clip_count,
                "exercises": ex_summaries,
            })

        # 2. Completed Cardio & Ruck Sessions
        raw_metas = [
            m for m in (backup.get("workoutsMeta") or [])
            if isinstance(m, dict)
            and m.get("status") == "saved"
            and m.get("startEpochMs")
            and (m.get("equipment") != "strength" or m.get("programId") == "ruck")
        ]
        raw_metas.sort(key=lambda m: float(m.get("startEpochMs") or 0))
        for m in raw_metas:
            start_ms = float(m["startEpochMs"])
            ymd = datetime.fromtimestamp(start_ms / 1000.0).strftime("%Y-%m-%d")
            mod = modality_of(m)
            rpe_val = m.get("rpe")
            _ensure_day(ymd)["cardioDone"].append({
                "id": str(m.get("id") or ""),
                "name": str(m.get("name") or EQUIPMENT_LABEL.get(mod, "Cardio")),
                "equipment": str(m.get("equipment") or mod),
                "modality": mod,
                "equipmentLabel": EQUIPMENT_LABEL.get(mod, mod.title()),
                "seconds": int(round(float(m.get("seconds") or 0))),
                "avgW": int(round(float(m.get("avgW") or 0))),
                "maxW": int(round(float(m.get("maxW") or 0))),
                "avgHr": int(round(float(m.get("avgHr") or 0))),
                "maxHr": int(round(float(m.get("maxHr") or 0))),
                "kj": int(round(float(m.get("kj") or 0))),
                "rpe": float(rpe_val) if isinstance(rpe_val, (int, float)) else None,
            })

        # 3. Projected Plan & Carry-Overs
        proj = project_plan(plan, queue, today, rest_day)
        carry_keys = {
            str(c["planSlot"])
            for c in (queue.get("carryOver") or [])
            if isinstance(c, dict) and c.get("planSlot")
        }

        def _build_routine_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
            labs = superset_labels(items)
            out_items: list[dict[str, Any]] = []
            for idx, it in enumerate(items):
                ex_id = str(it.get("exId") or "")
                meta = _ex_meta(ex_id)
                out_items.append({
                    "label": labs[idx],
                    "exId": ex_id,
                    "name": meta["name"],
                    "ss": bool(it.get("ss")),
                    "rxLine": _resolve_rx_line(it, meta, unit),
                    "last": latest_by_ex.get(ex_id, ""),
                })
            return out_items

        for p in proj:
            step = p["step"]
            s_idx = int(step["index"])
            for si, slot in enumerate(step.get("slots") or []):
                k = slot_key(s_idx, si)
                st_state = p["slotStates"][si]
                s_date = p["slotDates"][si] or p["date"]
                if not s_date:
                    continue
                mod = modality_of(slot)
                is_carry = k in carry_keys
                target_ymd = today if (is_carry and s_date < today) else s_date
                day_ent = _ensure_day(target_ymd)
                slot_title = str(slot.get("name") or "Workout")
                matched_r = _match_routine_by_title(slot_title, routines) if mod == "strength" else None
                item_payload: dict[str, Any] = {
                    "planSlot": k,
                    "stepIndex": s_idx,
                    "week": int(step["week"]),
                    "stepTitle": str(step["title"]),
                    "title": str(matched_r["name"]) if matched_r and matched_r.get("name") else slot_title,
                    "rawTitle": slot_title,
                    "equipment": str(slot.get("equipment") or "strength"),
                    "modality": mod,
                    "equipmentLabel": EQUIPMENT_LABEL.get(mod, mod.title()),
                    "minutes": max(1, int(round(float(slot.get("seconds") or 0) / 60.0))),
                    "description": "" if mod == "ruck" else str(slot.get("description") or ""),
                    "carried": is_carry,
                    "exercises": _build_routine_items(matched_r.get("items") or []) if matched_r else [],
                }
                if st_state == "pending":
                    if target_ymd >= today:
                        day_ent["planned"].append(item_payload)
                elif st_state == "skipped":
                    day_ent["skipped"].append(item_payload)
                elif st_state == "done":
                    has_local = any(l.get("planSlot") == k for l in day_ent["liftsDone"]) or (
                        mod != "strength" and len(day_ent["cardioDone"]) > 0
                    )
                    if not has_local:
                        day_ent["externalDone"].append(item_payload)

        # 4. Carry-over / Make-up Extras
        for x in queue.get("extras") or []:
            if not isinstance(x, dict):
                continue
            mod = modality_of(x)
            ex_id_str = str(x.get("id") or "")
            k = f"extra:{ex_id_str}"
            done_d = x.get("doneDate")
            skip_d = x.get("skippedDate")
            x_date = str(x.get("date") or today)
            raw_items = [it for it in (x.get("items") or []) if isinstance(it, dict)]
            ex_payload: dict[str, Any] = {
                "id": ex_id_str,
                "planSlot": k,
                "title": str(x.get("name") or "Extra Workout"),
                "equipment": str(x.get("equipment") or "strength"),
                "modality": mod,
                "equipmentLabel": EQUIPMENT_LABEL.get(mod, mod.title()),
                "minutes": max(1, int(round(float(x.get("seconds") or 0) / 60.0))),
                "description": str(x.get("description") or ""),
                "carried": True,
                "exercises": _build_routine_items(raw_items) if raw_items else [],
            }
            if done_d:
                day_ent = _ensure_day(str(done_d))
                has_local = any(
                    l.get("planSlot") == k or l.get("name") == ex_payload["title"]
                    for l in day_ent["liftsDone"]
                ) or any(
                    c.get("name") == ex_payload["title"]
                    for c in day_ent["cardioDone"]
                )
                if not has_local:
                    day_ent["externalDone"].append(ex_payload)
            elif skip_d:
                _ensure_day(str(skip_d))["skipped"].append(ex_payload)
            else:
                target_ymd = today if x_date <= today else x_date
                _ensure_day(target_ymd)["extras"].append(ex_payload)

        # 5. Live Wallboard Standby Completed Overlay (bridges DriveSync lag)
        sb = wb.get("standby") if isinstance(wb.get("standby"), dict) else {}
        sb_ymd = str(sb.get("ymd") or "")
        if sb_ymd == today and isinstance(sb.get("completedItems"), list):
            day_ent = _ensure_day(today)
            existing_names = {
                str(l.get("name") or "").strip().lower() for l in day_ent["liftsDone"]
            } | {
                str(c.get("name") or "").strip().lower() for c in day_ent["cardioDone"]
            }
            for ci in sb["completedItems"]:
                if not isinstance(ci, dict):
                    continue
                title = str(ci.get("title") or "").strip()
                if not title or title.lower() in existing_names:
                    continue
                eq_lbl = str(ci.get("equipmentLabel") or "Strength")
                eq_low = eq_lbl.lower()
                mod = "strength" if "strength" in eq_low else ("ruck" if "ruck" in eq_low else "cardio")
                day_ent["liveDone"].append({
                    "title": title,
                    "equipmentLabel": eq_lbl,
                    "modality": mod,
                    "summary": str(ci.get("summary") or ""),
                })

        # Ensure DVR-only days also appear in `days` so film links surface
        for d_ymd in dvr_set:
            _ensure_day(d_ymd)

        # 6. Compute per-day modality dots & rest flags
        for ymd, day_ent in days.items():
            logged_kinds: set[str] = set()
            all_kinds: set[str] = set()
            for _ in day_ent["liftsDone"]:
                logged_kinds.add("strength")
                all_kinds.add("strength")
            for c in day_ent["cardioDone"]:
                k_mod = cal_kind_of(str(c.get("modality") or "cardio"))
                logged_kinds.add(k_mod)
                all_kinds.add(k_mod)
            for ld in day_ent["liveDone"]:
                k_mod = cal_kind_of(str(ld.get("modality") or "strength"))
                logged_kinds.add(k_mod)
                all_kinds.add(k_mod)
            for ex_done in day_ent["externalDone"]:
                k_mod = cal_kind_of(str(ex_done.get("modality") or "strength"))
                logged_kinds.add(k_mod)
                all_kinds.add(k_mod)
            for pl in day_ent["planned"]:
                all_kinds.add(cal_kind_of(str(pl.get("modality") or "strength")))
            for ex_p in day_ent["extras"]:
                all_kinds.add(cal_kind_of(str(ex_p.get("modality") or "strength")))

            day_ent["dots"] = [
                {
                    "kind": k_ord,
                    "logged": (k_ord in logged_kinds) or (ymd < today and k_ord in all_kinds),
                }
                for k_ord in KIND_ORDER
                if k_ord in all_kinds
            ]
            has_work = bool(
                day_ent["liftsDone"]
                or day_ent["cardioDone"]
                or day_ent["liveDone"]
                or day_ent["externalDone"]
                or day_ent["planned"]
                or day_ent["extras"]
            )
            day_ent["isRest"] = (rest_day is not None and ymd >= today and day_of_week(ymd) == rest_day and not has_work)

        cur_proj = next((p for p in proj if p["status"] == "current"), None)
        cur_week = int((cur_proj or {}).get("step", {}).get("week") or (plan["steps"][-1]["week"] if plan["steps"] else 1))
        step_index = int(queue.get("stepIndex") or 0)
        exported_ms = backup.get("exportedMs")
        upd_ms = int(exported_ms) if isinstance(exported_ms, (int, float)) else (int(backup_mtime * 1000) if backup_mtime else None)
        upd_lbl = ""
        if upd_ms:
            upd_lbl = datetime.fromtimestamp(upd_ms / 1000.0).strftime("%b %d · %I:%M %p").lstrip("0").replace(" 0", " ")

        return {
            "ok": True,
            "hasBackup": True,
            "today": today,
            "unit": unit,
            "restDay": rest_day,
            "planId": plan["id"],
            "planTitle": plan["title"],
            "stepIndex": step_index,
            "totalSteps": len(plan["steps"]),
            "currentWeek": cur_week,
            "weekThemes": WEEK_THEMES,
            "backupUpdatedMs": upd_ms,
            "backupUpdatedLabel": upd_lbl,
            "backupFile": str(backup_path) if backup_path else "",
            "dvrDays": sorted(dvr_set),
            "live": {
                "phoneConnected": phone_connected,
                "mode": wb_mode,
                "activeTitle": active_title,
                "activeSummary": active_summary,
            },
            "days": days,
        }


ARMORY_CALENDAR_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Armory Calendar · The Armory</title>
<style>
  :root{
    --bg:#080c12;--card:#111824;--inset:#0b1018;--line:#223044;
    --fg:#eef4fb;--mut:#8ca0b8;--blue:#2ea0ff;--green:#22c55e;
    --amber:#f59e0b;--red:#ef4444;--purple:#a855f7;
  }
  *{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
  [hidden]{display:none!important}
  body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.42 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;padding-bottom:44px}
  a{color:inherit;text-decoration:none}
  .head{position:sticky;top:0;z-index:30;background:rgba(8,12,18,.94);backdrop-filter:blur(10px);border-bottom:1px solid var(--line);padding:10px 16px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
  .head-l{display:flex;align-items:center;gap:10px;min-width:0;flex-wrap:wrap}
  .brand{font-weight:950;font-size:16px;letter-spacing:.04em;color:#fff;white-space:nowrap}
  .pill{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:999px;font-size:11px;font-weight:800;letter-spacing:.03em;background:#182232;color:var(--mut);border:1px solid var(--line);white-space:nowrap}
  .pill.ok{background:rgba(34,197,94,.16);border-color:rgba(34,197,94,.45);color:#86efac}
  .pill.live{background:rgba(46,160,255,.16);border-color:rgba(46,160,255,.45);color:#93c5fd}
  .pill.warn{background:rgba(245,158,11,.16);border-color:rgba(245,158,11,.45);color:#fde68a}
  .pill.err{background:rgba(239,68,68,.16);border-color:rgba(239,68,68,.45);color:#fca5a5}
  .head-r{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .btn{border:1px solid var(--line);background:#162233;color:var(--fg);font:700 13px/1.2 inherit;border-radius:10px;padding:8px 12px;min-height:36px;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:6px;transition:transform .06s ease,border-color .14s ease,background-color .14s ease;user-select:none;white-space:nowrap}
  .btn:hover:not(:disabled){border-color:#3a5273;background:#1c2b40}
  .btn:active:not(:disabled){transform:scale(.97)}
  .btn:disabled{opacity:.48;cursor:not-allowed;transform:none}
  .btn.sm{min-height:32px;padding:5px 10px;font-size:12px;border-radius:8px}
  .btn.ok{background:rgba(34,197,94,.18);border-color:rgba(34,197,94,.52);color:#bbf7d0}
  .btn.ok:hover:not(:disabled){background:rgba(34,197,94,.28)}
  .btn.pri{background:rgba(46,160,255,.20);border-color:rgba(46,160,255,.55);color:#e0f2fe}
  .btn.pri:hover:not(:disabled){background:rgba(46,160,255,.30)}
  .wrap{max-width:1240px;margin:0 auto;padding:14px 16px}
  .live-bar{background:linear-gradient(90deg,rgba(34,197,94,.14),rgba(46,160,255,.12));border:1px solid rgba(34,197,94,.45);border-radius:13px;padding:10px 14px;margin-bottom:14px;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
  .live-bar-t{font-weight:850;color:#fff;font-size:14px}
  .live-bar-s{font-size:12px;color:#bbf7d0}
  .cal-layout{display:grid;grid-template-columns:minmax(340px,440px) minmax(0,1fr);gap:14px;align-items:start}
  @media (max-width:860px){.cal-layout{grid-template-columns:1fr}}
  .card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 15px}
  .mc-h{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px}
  .mc-title{font-weight:900;font-size:17px;color:#fff}
  .mc-h-r{display:flex;align-items:center;gap:6px}
  .mc-arr{width:32px;height:32px;border-radius:8px;border:1px solid var(--line);background:var(--inset);color:var(--fg);font:800 17px/1 inherit;cursor:pointer;display:inline-flex;align-items:center;justify-content:center}
  .mc-arr:hover{border-color:#3a5273;background:#162233}
  .mc-dow{display:grid;grid-template-columns:repeat(7,1fr);gap:4px;margin-bottom:6px;text-align:center;font-size:11px;font-weight:800;color:var(--mut);letter-spacing:.05em}
  .mc-grid{display:grid;grid-template-columns:repeat(7,1fr);gap:5px}
  .mc-d{position:relative;min-height:54px;border-radius:10px;border:1px solid var(--line);background:var(--inset);color:var(--fg);padding:5px 4px 6px;display:flex;flex-direction:column;align-items:center;justify-content:space-between;cursor:pointer;font:inherit;transition:border-color .12s ease,background-color .12s ease}
  .mc-d:hover{border-color:#3d5678;background:#101927}
  .mc-d.out{opacity:.38}
  .mc-d.today{border-color:var(--blue);box-shadow:inset 0 0 0 1px rgba(46,160,255,.35)}
  .mc-d.sel{background:#15253b;border-color:#7cc4ff;box-shadow:0 0 0 1px rgba(124,196,255,.45)}
  .mc-d b{font-size:13px;font-weight:850;line-height:1.1;font-variant-numeric:tabular-nums}
  .mc-d.today b{color:#7cc4ff}
  .mc-dots{display:flex;align-items:center;justify-content:center;gap:4px;min-height:10px}
  .mc-dot{display:inline-block;width:8px;height:8px;border-radius:50%;flex-shrink:0}
  .mc-dot.strength{background:var(--blue);border:1.5px solid var(--blue)}
  .mc-dot.cardio{background:var(--green);border:1.5px solid var(--green)}
  .mc-dot.ruck{background:var(--amber);border:1.5px solid var(--amber)}
  .mc-dot.plan{background:transparent!important}
  .mc-rest{font-style:normal;font-size:9px;font-weight:800;letter-spacing:.04em;text-transform:uppercase;color:#64748b;line-height:1}
  .mc-dvr{position:absolute;top:4px;right:4px;width:5px;height:5px;border-radius:50%;background:#c084fc;opacity:.85}
  .mc-legend{display:flex;flex-wrap:wrap;align-items:center;gap:12px;margin-top:12px;padding-top:10px;border-top:1px solid rgba(255,255,255,.07);font-size:12px;color:var(--mut)}
  .mc-stat{display:inline-flex;align-items:center;gap:5px}
  .mc-stat b{color:var(--fg)}
  .mc-legend.sub{margin-top:6px;padding-top:0;border-top:0;font-size:11px;justify-content:space-between}
  .dz-head{display:flex;align-items:flex-start;justify-content:space-between;gap:10px;flex-wrap:wrap;padding-bottom:12px;margin-bottom:12px;border-bottom:1px solid rgba(255,255,255,.07)}
  .dz-date{font-size:20px;font-weight:950;color:#fff;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .dz-sub{font-size:12px;color:var(--mut);margin-top:2px}
  .dz-nav{display:flex;align-items:center;gap:6px}
  .slot-stack{display:flex;flex-direction:column;gap:10px}
  .slot-card{background:var(--inset);border:1px solid var(--line);border-radius:12px;padding:12px 13px}
  .slot-card.done{border-color:rgba(34,197,94,.38)}
  .slot-card.plan{border-color:rgba(46,160,255,.35)}
  .slot-card.carry{border-color:rgba(245,158,11,.42)}
  .slot-card.skip{opacity:.72}
  .slot-hd{display:flex;align-items:flex-start;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:8px}
  .slot-title{font-size:15px;font-weight:900;color:#fff;display:flex;align-items:center;gap:7px;flex-wrap:wrap}
  .slot-meta{font-size:12px;color:var(--mut);margin-top:2px}
  .slot-acts{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
  .mod-bar{display:inline-block;width:9px;height:9px;border-radius:3px;flex-shrink:0}
  .mod-bar.strength{background:var(--blue)}
  .mod-bar.cardio,.mod-bar.airbike,.mod-bar.spin,.mod-bar.treadmill{background:var(--green)}
  .mod-bar.ruck{background:var(--amber)}
  .ex-list{display:flex;flex-direction:column;gap:5px;margin-top:6px}
  .ex-row{display:grid;grid-template-columns:30px minmax(0,1fr) auto;gap:8px;align-items:baseline;background:#0e1520;border:1px solid rgba(255,255,255,.05);border-radius:8px;padding:6px 9px;font-size:12.5px}
  .ex-lbl{font-weight:900;color:#7cc4ff;font-size:11px}
  .ex-name{font-weight:750;color:#f1f5f9}
  .ex-last{display:block;font-size:11px;color:var(--mut);margin-top:1px}
  .ex-sum{font-weight:750;color:#cbd5e1;font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap}
  @media (max-width:560px){
    .ex-row{grid-template-columns:26px minmax(0,1fr);gap:4px 8px}
    .ex-sum{grid-column:2;text-align:left;white-space:normal;color:#93c5fd}
  }
  .stat-pills{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}
  .stat-pill{padding:3px 9px;border-radius:8px;background:#121b29;border:1px solid var(--line);font-size:12px;font-weight:700;color:#dbeafe;font-variant-numeric:tabular-nums}
  .slot-desc{font-size:12.5px;color:#cbd5e1;margin:4px 0 0;line-height:1.45}
  .empty-day{background:var(--inset);border:1px dashed var(--line);border-radius:12px;padding:24px 16px;text-align:center;color:var(--mut)}
  .empty-day b{display:block;color:#e2e8f0;font-size:15px;margin-bottom:4px}
  .toast{position:fixed;left:50%;bottom:18px;transform:translateX(-50%);background:#0f172a;border:1px solid var(--blue);color:#fff;padding:9px 16px;border-radius:999px;font-size:13px;font-weight:750;z-index:70;opacity:0;pointer-events:none;transition:opacity .18s ease;box-shadow:0 10px 26px rgba(0,0,0,.55);max-width:92vw;text-align:center}
  .toast.show{opacity:1}
</style>
</head>
<body>
<header class="head">
  <div class="head-l">
    <span class="brand">ARMORY CALENDAR</span>
    <span id="statusPill" class="pill">Loading…</span>
    <span id="syncPill" class="pill" hidden></span>
  </div>
  <div class="head-r">
    <a class="btn sm" href="/">⚙ Mission Control</a>
    <a class="btn ok sm" href="/remote">📱 Workout Remote</a>
    <a class="btn sm" href="/wallboard" target="_blank">📺 Wallboard</a>
    <button class="btn sm" type="button" id="refreshBtn" title="Refresh backup & live state">↻</button>
  </div>
</header>

<main class="wrap">
  <div id="liveBar" class="live-bar" hidden>
    <div>
      <div id="liveBarTitle" class="live-bar-t">Active Workout</div>
      <div id="liveBarSub" class="live-bar-s"></div>
    </div>
    <a class="btn ok sm" href="/remote">📱 Open Workout Remote</a>
  </div>

  <div class="cal-layout">
    <section class="card">
      <div class="mc-h">
        <span id="monthTitle" class="mc-title">Calendar</span>
        <div class="mc-h-r">
          <button id="todayBtn" class="btn sm pri" type="button" hidden>Today ↩</button>
          <button id="prevMonthBtn" class="mc-arr" type="button" aria-label="Previous month">‹</button>
          <button id="nextMonthBtn" class="mc-arr" type="button" aria-label="Next month">›</button>
        </div>
      </div>
      <div class="mc-dow"><span>S</span><span>M</span><span>T</span><span>W</span><span>T</span><span>F</span><span>S</span></div>
      <div id="monthGrid" class="mc-grid"></div>
      <div id="monthStats" class="mc-legend"></div>
      <div class="mc-legend sub">
        <span style="display:inline-flex;gap:10px;align-items:center">
          <span class="mc-stat"><u class="mc-dot strength"></u> logged</span>
          <span class="mc-stat"><u class="mc-dot strength plan"></u> planned</span>
          <span class="mc-stat"><span style="display:inline-block;width:6px;height:6px;border-radius:50%;background:#c084fc"></span> film</span>
        </span>
        <span id="phaseBadge"></span>
      </div>
    </section>

    <section class="card">
      <div class="dz-head">
        <div>
          <div id="dayTitle" class="dz-date">Select a day</div>
          <div id="daySub" class="dz-sub"></div>
        </div>
        <div class="dz-nav">
          <button id="prevDayBtn" class="btn sm" type="button" title="Previous day (←)">◀</button>
          <button id="nextDayBtn" class="btn sm" type="button" title="Next day (→)">▶</button>
        </div>
      </div>
      <div id="dayBody" class="slot-stack"></div>
    </section>
  </div>
</main>

<div id="toast" class="toast"></div>

<script>
let calState = null;
let viewYear = null;
let viewMonth = null; // 0-indexed
let selectedYmd = null;
let sseTimer = null;
let retryTimer = null;
let retryDelayMs = 2500;
let fetchInFlight = false;

function esc(v) {
  return String(v == null ? '' : v)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function parseYmd(ymd) {
  const [y, m, d] = String(ymd || '').split('-').map(Number);
  return { y, m, d };
}

function ymdOf(y, m0, d) {
  const dt = new Date(y, m0, d);
  return dt.getFullYear() + '-' + String(dt.getMonth() + 1).padStart(2, '0') + '-' + String(dt.getDate()).padStart(2, '0');
}

function shiftYmd(ymd, delta) {
  const p = parseYmd(ymd);
  return ymdOf(p.y, p.m - 1, p.d + delta);
}

function dowOf(ymd) {
  const p = parseYmd(ymd);
  return new Date(p.y, p.m - 1, p.d).getDay();
}

function fmtDur(sec) {
  const s = Math.max(0, Math.round(sec || 0));
  const m = Math.round(s / 60);
  if (m >= 60) return Math.floor(m / 60) + 'h ' + String(m % 60).padStart(2, '0') + 'm';
  return Math.max(1, m) + ' min';
}

function fmtHms(sec) {
  const s = Math.max(0, Math.round(sec || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  return h > 0
    ? h + ':' + String(m).padStart(2, '0') + ':' + String(r).padStart(2, '0')
    : m + ':' + String(r).padStart(2, '0');
}

let toastTimer = null;
function showToast(msg) {
  if (!msg) return;
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.classList.add('show');
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2600);
}

function selectDay(ymd, syncMonth) {
  if (!ymd || !/^\\d{4}-\\d{2}-\\d{2}$/.test(ymd)) return;
  selectedYmd = ymd;
  if (syncMonth !== false) {
    const p = parseYmd(ymd);
    viewYear = p.y;
    viewMonth = p.m - 1;
  }
  try {
    const u = new URL(window.location.href);
    u.searchParams.set('date', ymd);
    window.history.replaceState(null, '', u.pathname + u.search);
  } catch {}
  renderAll();
}

function renderAll() {
  if (!calState) return;
  const today = calState.today;
  if (!selectedYmd) {
    const qd = new URLSearchParams(window.location.search).get('date');
    selectedYmd = (qd && /^\\d{4}-\\d{2}-\\d{2}$/.test(qd)) ? qd : today;
  }
  if (viewYear == null || viewMonth == null) {
    const p = parseYmd(selectedYmd);
    viewYear = p.y;
    viewMonth = p.m - 1;
  }

  // Header status pills
  const live = calState.live || {};
  const stPill = document.getElementById('statusPill');
  const syncPill = document.getElementById('syncPill');
  if (live.phoneConnected) {
    stPill.className = 'pill ok';
    stPill.textContent = '● Pixel Live';
  } else if (calState.hasBackup) {
    stPill.className = 'pill live';
    stPill.textContent = 'Backup · ' + (calState.backupUpdatedLabel || 'Ready');
  } else {
    stPill.className = 'pill err';
    stPill.textContent = 'No Backup Found';
  }
  if (live.phoneConnected && calState.backupUpdatedLabel) {
    syncPill.hidden = false;
    syncPill.textContent = 'Backup · ' + calState.backupUpdatedLabel;
  } else {
    syncPill.hidden = true;
  }

  const liveBar = document.getElementById('liveBar');
  if (live.mode === 'lift' || live.mode === 'cardio') {
    liveBar.hidden = false;
    document.getElementById('liveBarTitle').textContent = 'Live Now · ' + (live.activeTitle || 'Workout');
    document.getElementById('liveBarSub').textContent = live.activeSummary || 'Active on Pixel';
  } else {
    liveBar.hidden = true;
  }

  // Month calendar grid
  const todayP = parseYmd(today);
  const offToday = viewYear !== todayP.y || viewMonth !== (todayP.m - 1) || selectedYmd !== today;
  document.getElementById('todayBtn').hidden = !offToday;
  const monthDt = new Date(viewYear, viewMonth, 1);
  document.getElementById('monthTitle').textContent = monthDt.toLocaleDateString([], { month: 'long', year: 'numeric' });

  const monthPrefix = viewYear + '-' + String(viewMonth + 1).padStart(2, '0');
  const firstYmd = monthPrefix + '-01';
  const daysInMonth = new Date(viewYear, viewMonth + 1, 0).getDate();
  const firstDow = new Date(viewYear, viewMonth, 1).getDay();
  const gridStart = shiftYmd(firstYmd, -firstDow);
  const weeks = Math.ceil((firstDow + daysInMonth) / 7);
  const daysMap = calState.days || {};
  const restDay = calState.restDay;

  let cellsHtml = '';
  for (let i = 0; i < weeks * 7; i++) {
    const ymd = shiftYmd(gridStart, i);
    const inMonth = ymd.slice(0, 7) === monthPrefix;
    const dEnt = daysMap[ymd];
    const dots = (dEnt && Array.isArray(dEnt.dots)) ? dEnt.dots : [];
    const dotsHtml = dots.map((dt) => '<u class="mc-dot ' + esc(dt.kind) + (dt.logged ? '' : ' plan') + '"></u>').join('');
    const isRest = dEnt ? !!dEnt.isRest : (restDay != null && ymd >= today && dowOf(ymd) === restDay);
    const restTag = (inMonth && isRest && !dots.length) ? '<em class="mc-rest">rest</em>' : '';
    const dvrDot = (dEnt && dEnt.hasDvr) ? '<span class="mc-dvr" title="GymCam film available"></span>' : '';
    const cls = [
      'mc-d',
      inMonth ? '' : 'out',
      ymd === today ? 'today' : '',
      ymd === selectedYmd ? 'sel' : '',
    ].filter(Boolean).join(' ');
    cellsHtml += '<button class="' + cls + '" type="button" data-cal-day="' + esc(ymd) + '" aria-label="' + esc(ymd) + '">'
      + dvrDot
      + '<b>' + Number(ymd.slice(8)) + '</b>'
      + '<span class="mc-dots">' + dotsHtml + '</span>'
      + restTag
      + '</button>';
  }
  document.getElementById('monthGrid').innerHTML = cellsHtml;

  // Monthly logged stats
  const counts = { strength: 0, cardio: 0, ruck: 0 };
  for (const [ymd, dEnt] of Object.entries(daysMap)) {
    if (ymd.slice(0, 7) !== monthPrefix) continue;
    counts.strength += (dEnt.liftsDone || []).length;
    for (const c of (dEnt.cardioDone || [])) {
      if (c.modality === 'ruck') counts.ruck++;
      else counts.cardio++;
    }
    for (const ld of (dEnt.liveDone || [])) {
      if (ld.modality === 'strength') counts.strength++;
      else if (ld.modality === 'ruck') counts.ruck++;
      else counts.cardio++;
    }
  }
  document.getElementById('monthStats').innerHTML =
    '<span class="mc-stat"><u class="mc-dot strength"></u>Strength <b>' + counts.strength + '</b></span>'
    + '<span class="mc-stat"><u class="mc-dot cardio"></u>Cardio <b>' + counts.cardio + '</b></span>'
    + '<span class="mc-stat"><u class="mc-dot ruck"></u>Ruck <b>' + counts.ruck + '</b></span>';

  const curStep = Math.min(Number(calState.stepIndex || 0) + 1, Number(calState.totalSteps || 24));
  document.getElementById('phaseBadge').textContent = 'Wk ' + (calState.currentWeek || 1) + ' · Step ' + curStep + '/' + (calState.totalSteps || 24);

  renderDayDetail(selectedYmd);
}

function renderDayDetail(ymd) {
  const p = parseYmd(ymd);
  const dt = new Date(p.y, p.m - 1, p.d);
  const dateLabel = dt.toLocaleDateString([], { weekday: 'long', month: 'short', day: 'numeric', year: 'numeric' });
  const isToday = ymd === calState.today;
  document.getElementById('dayTitle').innerHTML = esc(dateLabel) + (isToday ? ' <span class="pill live">TODAY</span>' : '');

  const dEnt = (calState.days && calState.days[ymd]) || null;
  const liftsDone = (dEnt && dEnt.liftsDone) || [];
  const cardioDone = (dEnt && dEnt.cardioDone) || [];
  const liveDone = (dEnt && dEnt.liveDone) || [];
  const externalDone = (dEnt && dEnt.externalDone) || [];
  const extras = (dEnt && dEnt.extras) || [];
  const planned = (dEnt && dEnt.planned) || [];
  const skipped = (dEnt && dEnt.skipped) || [];
  const hasDvr = !!(dEnt && dEnt.hasDvr);
  const phoneLive = !!(calState.live && calState.live.phoneConnected);

  const stepMeta = (planned[0] && planned[0].stepTitle)
    || (externalDone[0] && externalDone[0].stepTitle)
    || (skipped[0] && skipped[0].stepTitle)
    || '';
  const wkNum = (planned[0] && planned[0].week) || (externalDone[0] && externalDone[0].week) || null;
  const wkTheme = wkNum && calState.weekThemes ? calState.weekThemes[String(wkNum)] : '';
  document.getElementById('daySub').textContent = [stepMeta, wkTheme].filter(Boolean).join(' · ')
    || (hasDvr ? 'GymCam footage recorded on this day' : 'Armory training log & rolling schedule');

  const blocks = [];
  const filmBtn = hasDvr
    ? '<a class="btn sm pri" href="/?date=' + encodeURIComponent(ymd) + '#footage">🎬 Watch Film</a>'
    : '';

  for (const s of liftsDone) {
    const metaParts = [
      'Strength',
      s.durationSec ? fmtDur(s.durationSec) : '',
      s.sets ? s.sets + ' sets' : '',
      s.volumeDisp ? Number(s.volumeDisp).toLocaleString('en-US') + ' ' + (s.unit || 'lb') : '',
      s.rpe != null ? 'RPE ' + s.rpe : '',
      s.clipCount ? s.clipCount + ' clip' + (s.clipCount === 1 ? '' : 's') : '',
    ].filter(Boolean).join(' · ');
    const rowsHtml = (s.exercises || []).map((ex) =>
      '<div class="ex-row">'
      + '<span class="ex-lbl">' + esc(ex.label) + '</span>'
      + '<span class="ex-name">' + esc(ex.name) + '</span>'
      + '<span class="ex-sum">' + esc(ex.summary) + '</span>'
      + '</div>'
    ).join('');
    blocks.push(
      '<article class="slot-card done">'
      + '<div class="slot-hd"><div>'
      + '<div class="slot-title"><span class="mod-bar strength"></span><span>' + esc(s.name) + '</span><span class="pill ok">✓ Done</span></div>'
      + '<div class="slot-meta">' + esc(metaParts) + '</div>'
      + '</div><div class="slot-acts">' + filmBtn + '</div></div>'
      + (rowsHtml ? '<div class="ex-list">' + rowsHtml + '</div>' : '')
      + '</article>'
    );
  }

  for (const c of cardioDone) {
    const mod = c.modality || 'cardio';
    const pills = [
      c.seconds ? fmtHms(c.seconds) : '',
      c.avgW > 0 ? c.avgW + ' W avg' + (c.maxW > 0 ? ' · ' + c.maxW + ' W max' : '') : '',
      c.avgHr > 0 ? c.avgHr + ' bpm avg' + (c.maxHr > 0 ? ' · ' + c.maxHr + ' max' : '') : '',
      c.kj > 0 ? c.kj + ' kJ' : '',
      c.rpe != null ? 'RPE ' + c.rpe : '',
    ].filter(Boolean).map((pTxt) => '<span class="stat-pill">' + esc(pTxt) + '</span>').join('');
    blocks.push(
      '<article class="slot-card done">'
      + '<div class="slot-hd"><div>'
      + '<div class="slot-title"><span class="mod-bar ' + esc(mod) + '"></span><span>' + esc(c.name) + '</span><span class="pill ok">✓ Done</span></div>'
      + '<div class="slot-meta">' + esc(c.equipmentLabel) + (c.seconds ? ' · ' + fmtDur(c.seconds) : '') + '</div>'
      + '</div><div class="slot-acts">' + filmBtn + '</div></div>'
      + (pills ? '<div class="stat-pills">' + pills + '</div>' : '')
      + '</article>'
    );
  }

  for (const ld of liveDone) {
    blocks.push(
      '<article class="slot-card done">'
      + '<div class="slot-hd"><div>'
      + '<div class="slot-title"><span class="mod-bar ' + esc(ld.modality || 'strength') + '"></span><span>' + esc(ld.title) + '</span><span class="pill ok">✓ Done (Live)</span></div>'
      + '<div class="slot-meta">' + esc([ld.equipmentLabel, ld.summary].filter(Boolean).join(' · ')) + '</div>'
      + '</div></div>'
      + '</article>'
    );
  }

  for (const ed of externalDone) {
    blocks.push(
      '<article class="slot-card done">'
      + '<div class="slot-hd"><div>'
      + '<div class="slot-title"><span class="mod-bar ' + esc(ed.modality || 'cardio') + '"></span><span>' + esc(ed.title) + '</span><span class="pill ok">✓ Done</span></div>'
      + '<div class="slot-meta">' + esc([ed.equipmentLabel, ed.minutes ? ed.minutes + ' min' : ''].filter(Boolean).join(' · ')) + '</div>'
      + '</div><div class="slot-acts">' + filmBtn + '</div></div>'
      + '</article>'
    );
  }

  const pendingAll = extras.concat(planned);
  for (const item of pendingAll) {
    const mod = item.modality || 'strength';
    const isStrength = item.equipment === 'strength' && mod !== 'ruck';
    const badge = item.carried
      ? '<span class="pill warn">Carry-over</span>'
      : '<span class="pill live">Planned</span>';
    const startBtn = isStrength && item.planSlot
      ? '<button class="btn ok sm" type="button" data-start-slot="' + esc(item.planSlot) + '"' + (phoneLive ? '' : ' disabled title="Open Armory Fit on Pixel (gym Wi-Fi) to start remotely"') + '>▶ Start in Remote</button>'
      : '';
    const exRows = (item.exercises || []).map((ex) =>
      '<div class="ex-row">'
      + '<span class="ex-lbl">' + esc(ex.label) + '</span>'
      + '<span><span class="ex-name">' + esc(ex.name) + '</span>' + (ex.last ? '<span class="ex-last">Last: ' + esc(ex.last) + '</span>' : '') + '</span>'
      + '<span class="ex-sum">' + esc(ex.rxLine) + '</span>'
      + '</div>'
    ).join('');
    blocks.push(
      '<article class="slot-card ' + (item.carried ? 'carry' : 'plan') + '">'
      + '<div class="slot-hd"><div>'
      + '<div class="slot-title"><span class="mod-bar ' + esc(mod) + '"></span><span>' + esc(item.title) + '</span>' + badge + '</div>'
      + '<div class="slot-meta">' + esc([item.equipmentLabel, item.minutes ? item.minutes + ' min' : ''].filter(Boolean).join(' · ')) + '</div>'
      + '</div><div class="slot-acts">' + startBtn + '</div></div>'
      + (exRows ? '<div class="ex-list">' + exRows + '</div>' : (item.description ? '<p class="slot-desc">' + esc(item.description) + '</p>' : ''))
      + '</article>'
    );
  }

  for (const sk of skipped) {
    blocks.push(
      '<article class="slot-card skip">'
      + '<div class="slot-hd"><div>'
      + '<div class="slot-title"><span class="mod-bar ' + esc(sk.modality || 'strength') + '"></span><span>' + esc(sk.title) + '</span><span class="pill">(skipped)</span></div>'
      + '<div class="slot-meta">' + esc([sk.equipmentLabel, sk.minutes ? sk.minutes + ' min' : ''].filter(Boolean).join(' · ')) + '</div>'
      + '</div></div>'
      + '</article>'
    );
  }

  if (!blocks.length) {
    const isRest = dEnt ? !!dEnt.isRest : (calState.restDay != null && ymd >= calState.today && dowOf(ymd) === calState.restDay);
    if (isRest) {
      blocks.push('<div class="empty-day"><b>Rest &amp; Recovery Day</b><span>No workouts scheduled — enjoy the day off.</span>' + (hasDvr ? '<div style="margin-top:10px">' + filmBtn + '</div>' : '') + '</div>');
    } else if (hasDvr) {
      blocks.push('<div class="empty-day"><b>GymCam Footage Recorded</b><span>No logged workout entry in backup, but GymCam captured video on this day.</span><div style="margin-top:10px">' + filmBtn + '</div></div>');
    } else {
      blocks.push('<div class="empty-day"><b>No Workouts on This Day</b><span>Select another highlighted date or use the arrows to browse.</span></div>');
    }
  }

  document.getElementById('dayBody').innerHTML = blocks.join('');
}

async function fetchCalendarState(opts) {
  if (fetchInFlight) return;
  fetchInFlight = true;
  const ctrl = new AbortController();
  const tmo = setTimeout(() => ctrl.abort(), 10000);
  try {
    const r = await fetch('/api/calendar/state?t=' + Date.now(), { cache: 'no-store', signal: ctrl.signal });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const data = await r.json();
    if (!data || typeof data !== 'object' || !data.today) {
      throw new Error('Invalid calendar payload');
    }
    retryDelayMs = 2500;
    if (retryTimer) {
      clearTimeout(retryTimer);
      retryTimer = null;
    }
    calState = data;
    renderAll();
  } catch (err) {
    console.error('[armory-calendar] state load failed:', err);
    const reason = (err && err.name === 'AbortError')
      ? 'Timed out'
      : ((err && err.message) || 'Network error');
    if (!calState) {
      const stPill = document.getElementById('statusPill');
      if (stPill) {
        stPill.className = 'pill err';
        stPill.textContent = reason + ' · retrying…';
      }
      const dayBody = document.getElementById('dayBody');
      if (dayBody) {
        dayBody.innerHTML = '<div class="empty-day"><b>Could Not Load Calendar</b><span>'
          + esc(reason) + ' — retrying automatically.</span>'
          + '<div style="margin-top:10px"><button class="btn sm pri" type="button" data-retry-cal="1">↻ Retry Now</button></div></div>';
      }
      if (!retryTimer) {
        const waitMs = retryDelayMs;
        retryDelayMs = Math.min(10000, Math.round(retryDelayMs * 1.6));
        retryTimer = setTimeout(() => {
          retryTimer = null;
          void fetchCalendarState();
        }, waitMs);
      }
    } else if (opts && opts.manual) {
      showToast('Refresh failed: ' + reason);
    }
  } finally {
    clearTimeout(tmo);
    fetchInFlight = false;
  }
}

document.addEventListener('click', async (ev) => {
  const t = ev.target;
  const retryBtn = t.closest('[data-retry-cal]');
  if (retryBtn) {
    if (retryTimer) {
      clearTimeout(retryTimer);
      retryTimer = null;
    }
    retryDelayMs = 2500;
    const stPill = document.getElementById('statusPill');
    if (stPill) {
      stPill.className = 'pill';
      stPill.textContent = 'Retrying…';
    }
    void fetchCalendarState({ manual: true });
    return;
  }
  const dayBtn = t.closest('[data-cal-day]');
  if (dayBtn) {
    selectDay(dayBtn.getAttribute('data-cal-day'), true);
    return;
  }
  const startBtn = t.closest('[data-start-slot]');
  if (startBtn) {
    const slot = startBtn.getAttribute('data-start-slot');
    startBtn.disabled = true;
    try {
      const r = await fetch('/api/remote/cmd', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'start_workout', payload: { planSlot: slot } }),
      });
      const d = await r.json().catch(() => ({}));
      if (r.ok && d.ok) {
        window.location.href = '/remote';
        return;
      }
      showToast((d && (d.error || d.message)) || 'Could not start workout remotely');
    } catch {
      showToast('OptiPlex unreachable');
    } finally {
      startBtn.disabled = false;
    }
  }
});

document.getElementById('prevMonthBtn').addEventListener('click', () => {
  if (viewMonth == null) return;
  viewMonth--;
  if (viewMonth < 0) { viewMonth = 11; viewYear--; }
  renderAll();
});

document.getElementById('nextMonthBtn').addEventListener('click', () => {
  if (viewMonth == null) return;
  viewMonth++;
  if (viewMonth > 11) { viewMonth = 0; viewYear++; }
  renderAll();
});

document.getElementById('todayBtn').addEventListener('click', () => {
  if (!calState) return;
  selectDay(calState.today, true);
});

document.getElementById('prevDayBtn').addEventListener('click', () => {
  if (!selectedYmd) return;
  selectDay(shiftYmd(selectedYmd, -1), true);
});

document.getElementById('nextDayBtn').addEventListener('click', () => {
  if (!selectedYmd) return;
  selectDay(shiftYmd(selectedYmd, 1), true);
});

document.getElementById('refreshBtn').addEventListener('click', () => {
  if (retryTimer) {
    clearTimeout(retryTimer);
    retryTimer = null;
  }
  retryDelayMs = 2500;
  void fetchCalendarState({ manual: true });
  showToast('Refreshing calendar…');
});

document.addEventListener('keydown', (ev) => {
  const act = document.activeElement;
  if (act && (act.tagName === 'INPUT' || act.tagName === 'TEXTAREA' || act.tagName === 'SELECT')) return;
  if (ev.key === 'ArrowLeft' && selectedYmd) {
    ev.preventDefault();
    selectDay(shiftYmd(selectedYmd, -1), true);
  } else if (ev.key === 'ArrowRight' && selectedYmd) {
    ev.preventDefault();
    selectDay(shiftYmd(selectedYmd, 1), true);
  }
});

function connectSse() {
  try {
    const es = new EventSource('/wallboard/events');
    es.onmessage = () => {
      if (sseTimer) return;
      sseTimer = setTimeout(() => {
        sseTimer = null;
        void fetchCalendarState();
      }, 600);
    };
    es.onerror = () => {
      if (es.readyState === EventSource.CLOSED) {
        setTimeout(connectSse, 4000);
      }
    };
  } catch {}
}

void fetchCalendarState();
connectSse();
setInterval(fetchCalendarState, 30000);
</script>
</body>
</html>
"""
