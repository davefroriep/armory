import { rpmForWatts, wattsForRpm } from './airbikeCurve';
import { fmtPace } from './gps';

export const BASE_FTP = 182;

export function fmtRpm(rpm: number): string {
  return String(Math.round(rpm));
}

export type PhaseKind = 'warmup' | 'work' | 'steady' | 'float' | 'rest' | 'cooldown';

export interface Segment {
  kind: PhaseKind;
  /** Short phase label shown in the banner (e.g. "WORK"). */
  label: string;
  /** Rep / set chip (e.g. "REP 2/4"). */
  tag?: string;
  seconds: number;
  /** Target pedal RPM (null = free / full rest; recommended spin cadence when `watts` is set). */
  rpm: number | null;
  /** Direct ERG wattage target (used by Bowflex C7 / SS2K Spin; null/undefined = derive from AirBike RPM curve). */
  watts?: number | null;
  /** Target belt speed in MPH (used by Horizon T101 Treadmill). */
  mph?: number | null;
  /** Target incline in % grade (used by Horizon T101 Treadmill). */
  incline?: number | null;
  /** All-out effort: `rpm` is a minimum, not a corridor. */
  allOut?: boolean;
  /**
   * Heart-rate gated recovery. `seconds` is the nominal (timer) length and also the floor; the block then
   * stays open until HR has dropped to the recovery target, at most `maxSec`.
   */
  gate?: Gate;
}

export interface Gate {
  minSec: number;
  maxSec: number;
}

export type ProgramGroup = 'z2' | 'z5' | 'hiit' | 'goal';

export interface GoalSpec {
  type: 'time' | 'cal';
  unit: string;
  def: number;
  min: number;
  max: number;
  step: number;
}

export interface Program {
  id: string;
  name: string;
  /** Name used on Intervals.icu activities. */
  intervalsName: string;
  blurb: string;
  group: ProgramGroup | 'free';
  zone: 'Z2' | 'Z5' | null;
  /** Owning machine (defaults to `'airbike'` for existing programs). */
  equipment?: 'airbike' | 'spin' | 'treadmill';
  segments: Segment[];
  goal?: GoalSpec;
  /** Pace used by the metronome when the program has no segment targets (free ride / goals). */
  paceRpm?: number;
  /** Tucked into the "Hidden" shelf until the athlete restores it. */
  hidden?: boolean;
}

export const PHASE_COLOR: Record<PhaseKind, string> = {
  warmup: '#f59e0b',
  work: '#ff4d2e',
  steady: '#22c55e',
  float: '#22d3ee',
  rest: '#64748b',
  cooldown: '#14b8a6',
};

const WARM_RPM = 44;
const EASY_RPM = 40;
export const FREE_PACE_RPM = 45;

const s = (kind: PhaseKind, label: string, seconds: number, rpm: number | null, extra: Partial<Segment> = {}): Segment => ({
  kind, label, seconds, rpm, ...extra,
});

const warmup = (): Segment => s('warmup', 'WARM-UP', 300, WARM_RPM);

/** WU + N x (work / easy) where the final easy block is the cool-down. */
function repeats(n: number, workSec: number, workRpm: number, easySec: number, gateMaxSec?: number): Segment[] {
  const out: Segment[] = [warmup()];
  for (let i = 1; i <= n; i++) {
    out.push(s('work', 'WORK', workSec, workRpm, { tag: `REP ${i}/${n}` }));
    out.push(i < n
      ? s('rest', 'EASY SPIN', easySec, EASY_RPM, { tag: `REP ${i}/${n}`, ...(gateMaxSec ? { gate: { minSec: easySec, maxSec: gateMaxSec } } : {}) })
      : s('cooldown', 'COOL-DOWN', easySec, EASY_RPM));
  }
  return out;
}

function billat(): Segment[] {
  const out: Segment[] = [warmup()];
  const sets = 2, reps = 8;
  for (let st = 1; st <= sets; st++) {
    for (let r = 1; r <= reps; r++) {
      out.push(s('work', 'WORK', 60, 56, { tag: `SET ${st}/${sets} - REP ${r}/${reps}` }));
      if (r < reps) out.push(s('float', 'FLOAT', 30, EASY_RPM, { tag: `SET ${st}/${sets} - KEEP FAN MOVING` }));
    }
    if (st < sets) out.push(s('rest', 'SET REST', 180, null, { tag: 'FULL REST OR <=35 RPM', gate: { minSec: 180, maxSec: 300 } }));
  }
  out.push(s('cooldown', 'COOL-DOWN', 120, EASY_RPM));
  return out;
}

function rounds(n: number, workSec: number, restSec: number, workRpm: number): Segment[] {
  const out: Segment[] = [];
  for (let i = 1; i <= n; i++) {
    out.push(s('work', 'ALL OUT', workSec, workRpm, { tag: `ROUND ${i}/${n}`, allOut: true }));
    out.push(s('rest', 'EASY SPIN', restSec, EASY_RPM, { tag: `ROUND ${i}/${n}` }));
  }
  return out;
}

/**
 * Default library order = preferred first. The athlete can reorder / hide programs from the AirBike
 * screen (hold a card); that choice is stored in settings, so editing this list never needs a rebuild
 * to keep their arrangement.
 *
 * Whole-integer AirBike work RPM defaults: 54 (218 W) / 55 (228 W) / 56 (240 W).
 */
export const PROGRAMS: Program[] = [
  {
    id: 'n4x4', name: 'Norwegian 4×4', intervalsName: 'AirBike Z5 — Norwegian 4×4', group: 'z5', zone: 'Z5',
    blurb: 'NTNU CERG · 4 × 4:00 / 3:00 easy. Chase HR ≥ 90%.', segments: repeats(4, 240, 54, 180, 300),
  },
  {
    id: 'v5x3', name: 'Classic VO2 5×3', intervalsName: 'AirBike Z5 — Classic VO2 5×3', group: 'z5', zone: 'Z5',
    blurb: 'Macro-intervals · 5 × 3:00 / 2:00 easy. Chase HR ≥ 90%.', segments: repeats(5, 180, 55, 120, 240),
  },
  {
    id: 'b6030', name: 'Billat 60/30', intervalsName: 'AirBike Z5 — Billat 60/30', group: 'z5', zone: 'Z5',
    blurb: '2 × 8 × (60s work / 30s float). Fast clock, keep the fan moving.', segments: billat(),
  },
  {
    id: 'sprint1020', name: 'Sprint 10/20', intervalsName: 'AirBike Sprint 10/20', group: 'hiit', zone: null,
    blurb: '8 rounds of 10s all-out (65+ RPM) / 20s easy. Painless 4-minute hit.', segments: rounds(8, 10, 20, 65),
  },
  {
    id: 'p6x2', name: 'Cardiac Power 6×2', intervalsName: 'AirBike Z5 — Cardiac Power 6×2', group: 'z5', zone: 'Z5', hidden: true,
    blurb: 'Jamieson-style · 6 × 2:00 / 2:00 easy.', segments: repeats(6, 120, 56, 120, 300),
  },
  {
    id: 'tabata', name: 'Tabata 20/10', intervalsName: 'AirBike Tabata 20/10', group: 'hiit', zone: null, hidden: true,
    blurb: '8 rounds of 20s all-out (65+ RPM) / 10s easy. High dread, little carry-over.', segments: rounds(8, 20, 10, 65),
  },
  {
    id: 'z2', name: 'Zone 2 Base', intervalsName: 'AirBike Z2', group: 'z2', zone: 'Z2', hidden: true,
    blurb: 'Aerobic base · 45:00 steady (Z2 lives on spin / treadmill).',
    segments: [
      s('warmup', 'WARM-UP', 300, EASY_RPM),
      s('steady', 'ZONE 2', 2700, 45),
      s('cooldown', 'COOL-DOWN', 300, EASY_RPM),
    ],
  },
  {
    id: 'free', name: 'Free Ride', intervalsName: 'AirBike Free Ride', group: 'free', zone: null,
    blurb: 'No program. Just ride and record.', segments: [], paceRpm: FREE_PACE_RPM,
  },
];

export const SPIN_FREE_PACE_RPM = 85;

function spinRepeats(n: number, workSec: number, workW: number, workRpm: number, easySec: number, gateMaxSec: number): Segment[] {
  const out: Segment[] = [s('warmup', 'WARM-UP', 300, 82, { watts: 105 })];
  for (let i = 1; i <= n; i++) {
    out.push(s('work', 'WORK', workSec, workRpm, { watts: workW, tag: `REP ${i}/${n}` }));
    out.push(i < n
      ? s('rest', 'EASY SPIN', easySec, 80, { watts: 105, tag: `REP ${i}/${n}`, gate: { minSec: easySec, maxSec: gateMaxSec } })
      : s('cooldown', 'COOL-DOWN', easySec, 78, { watts: 95 }));
  }
  return out;
}

function spinBillat(): Segment[] {
  const out: Segment[] = [s('warmup', 'WARM-UP', 300, 82, { watts: 105 })];
  const sets = 2, reps = 8;
  for (let st = 1; st <= sets; st++) {
    for (let r = 1; r <= reps; r++) {
      out.push(s('work', 'WORK', 60, 90, { watts: 245, tag: `SET ${st}/${sets} - REP ${r}/${reps}` }));
      if (r < reps) out.push(s('float', 'FLOAT', 30, 78, { watts: 110, tag: `SET ${st}/${sets} - KEEP SPINNING` }));
    }
    if (st < sets) out.push(s('rest', 'SET REST', 180, 75, { watts: 95, tag: 'EASY RECOVERY', gate: { minSec: 180, maxSec: 300 } }));
  }
  out.push(s('cooldown', 'COOL-DOWN', 120, 78, { watts: 95 }));
  return out;
}

/**
 * Calibrated Bowflex C7 + SS2K Auto-ERG Spin library (`0%–50%`, 20–542 W model).
 * Work blocks drive SS2K `SET_MODE:1` / `SET_WATTS:<w>` automatically, keeping load locked across 50–110 RPM.
 */
export const SPIN_PROGRAMS: Program[] = [
  {
    id: 'spin-z2', name: 'Zone 2 Base (45m)', intervalsName: 'Spin Bike Z2 (45m)', group: 'z2', zone: 'Z2', equipment: 'spin',
    blurb: 'Aerobic base · 35m @ 129 W (71% FTP, ~85 RPM) + 5m WU/CD. Auto-ERG.',
    segments: [
      s('warmup', 'WARM-UP', 300, 82, { watts: 100 }),
      s('steady', 'ZONE 2', 2100, 85, { watts: 129 }),
      s('cooldown', 'COOL-DOWN', 300, 80, { watts: 95 }),
    ],
  },
  {
    id: 'spin-z2-25', name: 'Zone 2 Top-Off (25m)', intervalsName: 'Spin Bike Z2 (25m)', group: 'z2', zone: 'Z2', equipment: 'spin',
    blurb: 'Galloway run top-off · 19m @ 129 W (~85 RPM) + 3m WU/CD. Auto-ERG.',
    segments: [
      s('warmup', 'WARM-UP', 180, 82, { watts: 100 }),
      s('steady', 'ZONE 2', 1140, 85, { watts: 129 }),
      s('cooldown', 'COOL-DOWN', 180, 80, { watts: 95 }),
    ],
  },
  {
    id: 'spin-z2-20', name: 'Zone 2 Top-Off (20m)', intervalsName: 'Spin Bike Z2 (20m)', group: 'z2', zone: 'Z2', equipment: 'spin', hidden: true,
    blurb: 'Wk 4 top-off · 16m @ 129 W (~85 RPM) + 2m WU/CD. Auto-ERG.',
    segments: [
      s('warmup', 'WARM-UP', 120, 82, { watts: 95 }),
      s('steady', 'ZONE 2', 960, 85, { watts: 129 }),
      s('cooldown', 'COOL-DOWN', 120, 80, { watts: 90 }),
    ],
  },
  {
    id: 'spin-n4x4', name: 'Norwegian 4×4 (ERG)', intervalsName: 'Spin Z5 — Norwegian 4×4', group: 'z5', zone: 'Z5', equipment: 'spin',
    blurb: 'NTNU CERG · 4 × 4:00 / 3:00 easy · Auto-ERG.',
    segments: spinRepeats(4, 240, 220, 85, 180, 300),
  },
  {
    id: 'spin-v5x3', name: 'Classic VO2 5×3 (ERG)', intervalsName: 'Spin Z5 — Classic VO2 5×3', group: 'z5', zone: 'Z5', equipment: 'spin',
    blurb: 'Macro-intervals · 5 × 3:00 / 2:00 easy · Auto-ERG.',
    segments: spinRepeats(5, 180, 225, 85, 120, 240),
  },
  {
    id: 'spin-b6030', name: 'Billat 60/30 (ERG)', intervalsName: 'Spin Z5 — Billat 60/30', group: 'z5', zone: 'Z5', equipment: 'spin',
    blurb: '2 × 8 × (60s / 30s) · Auto-ERG.',
    segments: spinBillat(),
  },
  {
    id: 'spin-p6x2', name: 'Cardiac Power 6×2 (ERG)', intervalsName: 'Spin Z5 — Cardiac Power 6×2', group: 'z5', zone: 'Z5', equipment: 'spin', hidden: true,
    blurb: 'Jamieson-style · 6 × 2:00 / 2:00 easy · Auto-ERG.',
    segments: spinRepeats(6, 120, 235, 88, 120, 300),
  },
  {
    id: 'spin-free', name: 'Free Ride', intervalsName: 'Spin Bike Free Ride', group: 'free', zone: null, equipment: 'spin',
    blurb: 'Manual SS2K gear control. Ride freely and record power, cadence & HR.',
    segments: [], paceRpm: SPIN_FREE_PACE_RPM,
  },
];

function gallowaySegments(
  wuSec: number,
  reps: number,
  jogSec: number,
  jogMph: number,
  walkSec: number,
  walkMph: number,
  inclinePct: number,
  cdSec: number,
): Segment[] {
  const out: Segment[] = [s('warmup', 'WARM-UP', wuSec, null, { mph: 3.0, incline: inclinePct })];
  for (let i = 1; i <= reps; i++) {
    out.push(s('work', 'JOG', jogSec, null, { mph: jogMph, incline: inclinePct, tag: `REP ${i}/${reps}` }));
    out.push(s('rest', 'WALK', walkSec, null, { mph: walkMph, incline: inclinePct, tag: `REP ${i}/${reps}` }));
  }
  out.push(s('cooldown', 'COOL-DOWN', cdSec, null, { mph: 2.5, incline: 0 }));
  return out;
}

/** Race-day Galloway intervals: 0 s forced warm-up/cool-down, starts immediately on JOG REP 1 with full race buffer. */
function gallowayRaceSegments(
  reps: number,
  jogSec: number,
  jogMph: number,
  walkSec: number,
  walkMph: number,
  inclinePct = 0,
): Segment[] {
  const out: Segment[] = [];
  for (let i = 1; i <= reps; i++) {
    out.push(s('work', 'JOG', jogSec, null, { mph: jogMph, incline: inclinePct, tag: `REP ${i}/${reps}` }));
    out.push(s('rest', 'WALK', walkSec, null, { mph: walkMph, incline: inclinePct, tag: `REP ${i}/${reps}` }));
  }
  return out;
}

function treadRepeats(
  n: number,
  workSec: number,
  workMph: number,
  workInc: number,
  restSec: number,
  restMph: number,
  restInc: number,
  gateMaxSec: number,
): Segment[] {
  const out: Segment[] = [s('warmup', 'WARM-UP', 300, null, { mph: 3.2, incline: 1.0 })];
  for (let i = 1; i <= n; i++) {
    out.push(s('work', 'WORK', workSec, null, { mph: workMph, incline: workInc, tag: `REP ${i}/${n}` }));
    out.push(i < n
      ? s('rest', 'EASY WALK', restSec, null, { mph: restMph, incline: restInc, tag: `REP ${i}/${n}`, gate: { minSec: restSec, maxSec: gateMaxSec } })
      : s('cooldown', 'COOL-DOWN', restSec, null, { mph: restMph, incline: restInc }));
  }
  return out;
}

/**
 * Calibrated Run / Horizon T101 Treadmill library (real-ground speed & physical grade).
 */
export const TREADMILL_PROGRAMS: Program[] = [
  {
    id: 'tread-galloway-1-1-20', name: 'Galloway 1:1 (20m)', intervalsName: 'Run Galloway 1:1 (20m)',
    group: 'z2', zone: 'Z2', equipment: 'treadmill',
    blurb: '1:1 intro · 8 × (1:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph) · 1.0% grade.',
    segments: gallowaySegments(180, 8, 60, 5.5, 60, 3.1, 1.0, 60),
  },
  {
    id: 'tread-galloway-1-1-25', name: 'Galloway 1:1 (25m)', intervalsName: 'Run Galloway 1:1 (25m)',
    group: 'z2', zone: 'Z2', equipment: 'treadmill', hidden: true,
    blurb: '1:1 consolidation · 10 × (1:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph) · 1.0% grade.',
    segments: gallowaySegments(180, 10, 60, 5.5, 60, 3.1, 1.0, 120),
  },
  {
    id: 'tread-galloway-1-1-28', name: 'Galloway 1:1 (28m)', intervalsName: 'Run Galloway 1:1 (28m)',
    group: 'z2', zone: 'Z2', equipment: 'treadmill',
    blurb: '1:1 long · 12 × (1:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph) · 1.0% grade.',
    segments: gallowaySegments(180, 12, 60, 5.5, 60, 3.1, 1.0, 60),
  },
  {
    id: 'tread-galloway-2-1-25', name: 'Galloway 2:1 (25m)', intervalsName: 'Run Galloway 2:1 (25m)',
    group: 'z2', zone: 'Z2', equipment: 'treadmill',
    blurb: '2:1 intro · 7 × (2:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph) · 1.0% grade.',
    segments: gallowaySegments(180, 7, 120, 5.5, 60, 3.1, 1.0, 60),
  },
  {
    id: 'tread-galloway-2-1-30', name: 'Galloway 2:1 (30m)', intervalsName: 'Run Galloway 2:1 (30m)',
    group: 'z2', zone: 'Z2', equipment: 'treadmill', hidden: true,
    blurb: '2:1 consolidation · 9 × (2:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph) · 1.0% grade.',
    segments: gallowaySegments(120, 9, 120, 5.5, 60, 3.1, 1.0, 60),
  },
  {
    id: 'tread-galloway-2-1-40', name: 'Galloway 2:1 Long (40m)', intervalsName: 'Run Galloway 2:1 Long (40m)',
    group: 'z2', zone: 'Z2', equipment: 'treadmill',
    blurb: '2:1 long run · 12 × (2:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph) · 1.0% grade.',
    segments: gallowaySegments(180, 12, 120, 5.5, 60, 3.1, 1.0, 60),
  },
  {
    id: 'tread-galloway-3-1-25', name: 'Galloway 3:1 (25m)', intervalsName: 'Run Galloway 3:1 (25m)',
    group: 'z2', zone: 'Z2', equipment: 'treadmill',
    blurb: '3:1 intro · 5 × (3:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph) · 1.0% grade.',
    segments: gallowaySegments(180, 5, 180, 5.5, 60, 3.1, 1.0, 120),
  },
  {
    id: 'tread-galloway-3-1-30', name: 'Galloway 3:1 (30m)', intervalsName: 'Run Galloway 3:1 (30m)',
    group: 'z2', zone: 'Z2', equipment: 'treadmill', hidden: true,
    blurb: '3:1 consolidation · 6 × (3:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph) · 1.0% grade.',
    segments: gallowaySegments(180, 6, 180, 5.5, 60, 3.1, 1.0, 180),
  },
  {
    id: 'tread-galloway-3-1-48', name: 'Galloway 3:1 Peak (48m)', intervalsName: 'Run Galloway 3:1 Peak (48m)',
    group: 'z2', zone: 'Z2', equipment: 'treadmill',
    blurb: 'Peak long run · 11 × (3:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph) · 1.0% grade.',
    segments: gallowaySegments(180, 11, 180, 5.5, 60, 3.1, 1.0, 60),
  },
  {
    id: 'tread-galloway-4-1-25', name: 'Galloway 4:1 Test (25m)', intervalsName: 'Run Galloway 4:1 Test (25m)',
    group: 'z2', zone: 'Z2', equipment: 'treadmill', hidden: true,
    blurb: '4:1 test · 4 × (4:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph) · 1.0% grade.',
    segments: gallowaySegments(180, 4, 240, 5.5, 60, 3.1, 1.0, 120),
  },
  {
    id: 'tread-galloway-4-1-35', name: 'Galloway 4:1 Dress (35m)', intervalsName: 'Run Galloway 4:1 Dress Rehearsal (35m)',
    group: 'z2', zone: 'Z2', equipment: 'treadmill',
    blurb: 'Dress rehearsal · 6 × (4:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph) · 1.0% grade.',
    segments: gallowaySegments(180, 6, 240, 5.5, 60, 3.1, 1.0, 120),
  },
  {
    id: 'tread-galloway-3-1-35', name: 'Galloway 3:1 Dress (35m)', intervalsName: 'Run Galloway 3:1 Dress Rehearsal (35m)',
    group: 'z2', zone: 'Z2', equipment: 'treadmill',
    blurb: 'Dress rehearsal · 8 × (3:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph) · 1.0% grade.',
    segments: gallowaySegments(120, 8, 180, 5.5, 60, 3.1, 1.0, 60),
  },
  {
    id: 'tread-galloway-3-1-20', name: 'Galloway 3:1 Shakeout (20m)', intervalsName: 'Run Galloway 3:1 Shakeout (20m)',
    group: 'z2', zone: 'Z2', equipment: 'treadmill', hidden: true,
    blurb: 'Race-week shakeout · 4 × (3:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph) · 1.0% grade.',
    segments: gallowaySegments(120, 4, 180, 5.5, 60, 3.1, 1.0, 120),
  },
  {
    id: 'tread-disney-10k', name: 'Disney 10K Race (3:1)', intervalsName: 'Disney 10K · Galloway',
    group: 'z2', zone: 'Z2', equipment: 'treadmill',
    blurb: 'Race day 6.2 mi · 100m buffer · 3:1 (2:1 / 3:1 / 4:1 live toggle) · 0s warm-up.',
    segments: gallowayRaceSegments(25, 180, 5.5, 60, 3.1, 0.0),
  },
  {
    id: 'tread-incline-z2', name: 'Zone 2 Incline Walk (45m)', intervalsName: 'Treadmill Z2 Incline Walk (45m)',
    group: 'z2', zone: 'Z2', equipment: 'treadmill',
    blurb: 'Zero-impact aerobic base · 35m @ 3.2 mph · 6.0% incline + 5m WU/CD.',
    segments: [
      s('warmup', 'WARM-UP', 300, null, { mph: 3.0, incline: 2.0 }),
      s('steady', 'INCLINE Z2', 2100, null, { mph: 3.2, incline: 6.0 }),
      s('cooldown', 'COOL-DOWN', 300, null, { mph: 2.5, incline: 0 }),
    ],
  },
  {
    id: 'tread-n4x4', name: 'Norwegian 4×4 Run', intervalsName: 'Treadmill Z5 — Norwegian 4×4',
    group: 'z5', zone: 'Z5', equipment: 'treadmill',
    blurb: 'NTNU CERG · 4 × 4:00 @ 6.0 mph (2.0%) / 3:00 walk @ 3.0 mph.',
    segments: treadRepeats(4, 240, 6.0, 2.0, 180, 3.0, 1.0, 300),
  },
  {
    id: 'tread-galloway-30-90', name: 'Galloway 30s/90s (20m)', intervalsName: 'Treadmill Galloway 30s/90s (20m)',
    group: 'z2', zone: 'Z2', equipment: 'treadmill', hidden: true,
    blurb: 'Run-walk durability · 8 × (30s jog @ 5.0 mph / 90s walk @ 3.2 mph) · 1.0% incline.',
    segments: gallowaySegments(180, 8, 30, 5.0, 90, 3.2, 1.0, 60),
  },
  {
    id: 'tread-galloway-30-60', name: 'Galloway 30s/60s (28m)', intervalsName: 'Treadmill Galloway 30s/60s (28m)',
    group: 'z2', zone: 'Z2', equipment: 'treadmill', hidden: true,
    blurb: 'Disney 10K build · 15 × (30s jog @ 5.2 mph / 60s walk @ 3.2 mph) · 1.0% incline.',
    segments: gallowaySegments(180, 15, 30, 5.2, 60, 3.2, 1.0, 150),
  },
  {
    id: 'tread-galloway-15', name: 'Galloway Shakeout (15m)', intervalsName: 'Treadmill Galloway Shakeout (15m)',
    group: 'z2', zone: 'Z2', equipment: 'treadmill', hidden: true,
    blurb: 'Easy aerobic flush · 8 × (30s jog @ 5.0 mph / 60s walk @ 3.2 mph) · 0.5% incline.',
    segments: gallowaySegments(120, 8, 30, 5.0, 60, 3.2, 0.5, 60),
  },
  {
    id: 'tread-ruck-climb', name: 'Indoor Ruck Climb (30m)', intervalsName: 'Treadmill Indoor Ruck Climb (30m)',
    group: 'z2', zone: 'Z2', equipment: 'treadmill', hidden: true,
    blurb: 'Tough Ruck prep · 24m @ 3.0 mph · 8.0% grade + 3m WU/CD.',
    segments: [
      s('warmup', 'WARM-UP', 180, null, { mph: 2.8, incline: 2.0 }),
      s('steady', 'RUCK CLIMB', 1440, null, { mph: 3.0, incline: 8.0 }),
      s('cooldown', 'COOL-DOWN', 180, null, { mph: 2.5, incline: 0 }),
    ],
  },
  {
    id: 'tread-free', name: 'Free Run / Walk', intervalsName: 'Treadmill Free Run',
    group: 'free', zone: null, equipment: 'treadmill',
    blurb: 'No program. Walk, jog or ruck at your own pace and record.',
    segments: [],
  },
];

let CUSTOM_PROGRAMS: Program[] = [];

export function sanitizeCustomPrograms(raw: unknown): Program[] {
  if (!Array.isArray(raw)) return [];
  const byId = new Map<string, Program>();
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue;
    const p = item as Partial<Program>;
    const id = typeof p.id === 'string' ? p.id.trim() : '';
    const name = typeof p.name === 'string' ? p.name.trim() : '';
    if (!id || !name || !Array.isArray(p.segments)) continue;
    const eq: 'airbike' | 'spin' | 'treadmill' =
      p.equipment === 'spin' || p.equipment === 'treadmill' ? p.equipment : 'airbike';
    const group: Program['group'] =
      p.group === 'z5' || p.group === 'hiit' || p.group === 'free' ? p.group : 'z2';
    const zone: Program['zone'] = p.zone === 'Z2' || p.zone === 'Z5' ? p.zone : null;
    const segments: Segment[] = [];
    for (const seg of p.segments) {
      if (!seg || typeof seg !== 'object') continue;
      const g = seg as Partial<Segment>;
      const secs = typeof g.seconds === 'number' && Number.isFinite(g.seconds) ? Math.max(5, Math.round(g.seconds)) : 0;
      if (!secs) continue;
      const kind: PhaseKind = PHASE_KINDS.includes(g.kind as PhaseKind) ? (g.kind as PhaseKind) : 'work';
      const cleaned: Segment = {
        kind,
        label: typeof g.label === 'string' && g.label.trim() ? g.label.trim() : kind.toUpperCase(),
        seconds: secs,
        rpm: typeof g.rpm === 'number' && Number.isFinite(g.rpm) ? g.rpm : null,
      };
      if (typeof g.tag === 'string' && g.tag.trim()) cleaned.tag = g.tag.trim();
      if (typeof g.watts === 'number' && Number.isFinite(g.watts)) cleaned.watts = g.watts;
      if (typeof g.mph === 'number' && Number.isFinite(g.mph)) cleaned.mph = Math.round(g.mph * 10) / 10;
      if (typeof g.incline === 'number' && Number.isFinite(g.incline)) cleaned.incline = clampTreadIncline(g.incline);
      if (g.allOut) cleaned.allOut = true;
      if (g.gate && typeof g.gate === 'object' && typeof g.gate.minSec === 'number' && typeof g.gate.maxSec === 'number') {
        cleaned.gate = { minSec: Math.max(5, Math.round(g.gate.minSec)), maxSec: Math.max(5, Math.round(g.gate.maxSec)) };
      }
      segments.push(cleaned);
    }
    if (segments.length === 0 && group !== 'free') continue;
    byId.set(id, {
      id,
      name,
      intervalsName: typeof p.intervalsName === 'string' && p.intervalsName.trim() ? p.intervalsName.trim() : name,
      group,
      zone,
      equipment: eq,
      blurb: typeof p.blurb === 'string' ? p.blurb.trim() : '',
      ...(p.hidden ? { hidden: true } : {}),
      segments,
    });
  }
  return Array.from(byId.values());
}

export function registerCustomPrograms(list: Program[] | null | undefined): void {
  CUSTOM_PROGRAMS = sanitizeCustomPrograms(list);
}

export function getCustomPrograms(): readonly Program[] {
  return CUSTOM_PROGRAMS;
}

export const programsForEquipment = (eq: 'airbike' | 'spin' | 'treadmill'): Program[] => {
  const base = eq === 'spin' ? SPIN_PROGRAMS : eq === 'treadmill' ? TREADMILL_PROGRAMS : PROGRAMS;
  const extras = CUSTOM_PROGRAMS.filter((p) => (p.equipment ?? 'airbike') === eq);
  if (extras.length === 0) return base;
  const overrideMap = new Map(extras.map((p) => [p.id, p]));
  const merged = base.map((p) => overrideMap.get(p.id) ?? p);
  const existingIds = new Set(base.map((p) => p.id));
  const appended = extras.filter((p) => !existingIds.has(p.id));
  if (appended.length === 0) return merged;
  const freeIdx = merged.findIndex((p) => p.group === 'free');
  if (freeIdx >= 0) {
    merged.splice(freeIdx, 0, ...appended);
    return merged;
  }
  return [...merged, ...appended];
};

export function defaultProgramTarget(p: Program): number | null {
  const ref = p.segments.find((g) => (g.kind === 'work' || g.kind === 'steady') && !g.allOut);
  if (!ref) return null;
  if (ref.mph != null) return Math.round(ref.mph * 10) / 10;
  if (ref.watts != null) return Math.round(ref.watts);
  if (ref.rpm != null) return Math.round(ref.rpm);
  return null;
}

export function clampProgramTarget(p: Program, value: number): number {
  const isTread = p.equipment === 'treadmill' || p.segments.some((g) => g.mph != null);
  if (isTread) {
    const rounded = Math.round(value * 10) / 10;
    return Math.max(1.0, Math.min(12.0, rounded));
  }
  const isSpin = p.equipment === 'spin' || p.segments.some((g) => g.watts != null);
  const rounded = Math.round(value);
  return isSpin ? Math.max(50, Math.min(550, rounded)) : Math.max(30, Math.min(85, rounded));
}

export function effectiveProgramTarget(p: Program, storedTargets?: Record<string, number> | null): number | null {
  const def = defaultProgramTarget(p);
  if (def == null) return null;
  const stored = storedTargets?.[p.id];
  if (typeof stored === 'number' && Number.isFinite(stored) && stored > 0) return clampProgramTarget(p, stored);
  return def;
}

export interface PhaseSetpointOverride {
  /** Speed (mph) for Treadmill, watts (W) for Spin, or RPM for AirBike. Non-primary phases only; primary work/steady target lives in `programTargets`. */
  target?: number;
  /** Treadmill grade in % (`0.0–10.0` in `0.5%` steps). */
  incline?: number;
  /** Phase duration in seconds (`30–900 s` in `30 s` steps), supported on `warmup` and `cooldown`. */
  seconds?: number;
}

export type ProgramPhaseOverrides = Partial<Record<PhaseKind, PhaseSetpointOverride>>;

export const PHASE_KINDS: readonly PhaseKind[] = ['warmup', 'work', 'steady', 'float', 'rest', 'cooldown'];

export function isPrimaryPhase(kind: PhaseKind): boolean {
  return kind === 'work' || kind === 'steady';
}

export function isEdgeDurationPhase(kind: PhaseKind): boolean {
  return kind === 'warmup' || kind === 'cooldown';
}

export function clampPhaseTarget(p: Program, kind: PhaseKind, value: number): number {
  if (isPrimaryPhase(kind)) return clampProgramTarget(p, value);
  const isTread = p.equipment === 'treadmill' || p.segments.some((g) => g.mph != null);
  if (isTread) {
    const rounded = Math.round(value * 10) / 10;
    return Math.max(0.5, Math.min(12.0, rounded));
  }
  const isSpin = p.equipment === 'spin' || p.segments.some((g) => g.watts != null);
  const rounded = Math.round(value);
  return isSpin ? Math.max(40, Math.min(550, rounded)) : Math.max(25, Math.min(85, rounded));
}

export function clampTreadIncline(value: number): number {
  const rounded = Math.round(value * 2) / 2;
  return Math.max(0, Math.min(10, rounded));
}

export function clampEdgeDuration(seconds: number): number {
  const rounded = Math.round(seconds / 30) * 30;
  return Math.max(30, Math.min(900, rounded));
}

export function segmentTargetValue(g: Segment): number | null {
  if (g.allOut) return null;
  if (g.mph != null) return Math.round(g.mph * 10) / 10;
  if (g.watts != null) return Math.round(g.watts);
  if (g.rpm != null) return Math.round(g.rpm);
  return null;
}

export function defaultPhaseSetpoint(
  p: Program,
  kind: PhaseKind,
): { target: number | null; incline: number | null; seconds: number | null } {
  const seg = p.segments.find((g) => g.kind === kind);
  if (!seg) return { target: null, incline: null, seconds: null };
  return {
    target: segmentTargetValue(seg),
    incline: seg.incline != null ? Math.round(seg.incline * 2) / 2 : (seg.mph != null ? 0 : null),
    seconds: isEdgeDurationPhase(kind) ? seg.seconds : null,
  };
}

export function pruneProgramPhaseOverrides(
  base: Program,
  overrides: ProgramPhaseOverrides | null | undefined,
): ProgramPhaseOverrides {
  if (!overrides) return {};
  const out: ProgramPhaseOverrides = {};
  for (const kind of PHASE_KINDS) {
    const ov = overrides[kind];
    if (!ov) continue;
    const def = defaultPhaseSetpoint(base, kind);
    const cleaned: PhaseSetpointOverride = {};
    if (!isPrimaryPhase(kind) && ov.target != null && Number.isFinite(ov.target) && ov.target > 0 && def.target != null) {
      const val = clampPhaseTarget(base, kind, ov.target);
      if (val !== def.target) cleaned.target = val;
    }
    if (ov.incline != null && Number.isFinite(ov.incline) && def.incline != null) {
      const inc = clampTreadIncline(ov.incline);
      if (inc !== def.incline) cleaned.incline = inc;
    }
    if (isEdgeDurationPhase(kind) && ov.seconds != null && Number.isFinite(ov.seconds) && ov.seconds > 0 && def.seconds != null) {
      const sec = clampEdgeDuration(ov.seconds);
      if (sec !== def.seconds) cleaned.seconds = sec;
    }
    if (Object.keys(cleaned).length > 0) out[kind] = cleaned;
  }
  return out;
}

export function extractProgramPhaseOverrides(base: Program, live: Program): ProgramPhaseOverrides {
  const raw: ProgramPhaseOverrides = {};
  for (const kind of PHASE_KINDS) {
    let seg: Segment | undefined;
    for (let i = live.segments.length - 1; i >= 0; i--) {
      if (live.segments[i].kind === kind) { seg = live.segments[i]; break; }
    }
    if (!seg) continue;
    const entry: PhaseSetpointOverride = {};
    const tv = segmentTargetValue(seg);
    if (!isPrimaryPhase(kind) && tv != null) entry.target = tv;
    if (seg.incline != null) entry.incline = Math.round(seg.incline * 2) / 2;
    if (isEdgeDurationPhase(kind)) entry.seconds = seg.seconds;
    if (Object.keys(entry).length > 0) raw[kind] = entry;
  }
  return pruneProgramPhaseOverrides(base, raw);
}

export function programPhaseOverridesEqual(
  a: ProgramPhaseOverrides | null | undefined,
  b: ProgramPhaseOverrides | null | undefined,
): boolean {
  for (const kind of PHASE_KINDS) {
    const oa = a?.[kind];
    const ob = b?.[kind];
    if ((oa?.target ?? null) !== (ob?.target ?? null)) return false;
    if ((oa?.incline ?? null) !== (ob?.incline ?? null)) return false;
    if ((oa?.seconds ?? null) !== (ob?.seconds ?? null)) return false;
  }
  return true;
}

export function applyProgramPhaseOverrides(
  p: Program,
  primaryTarget: number | null | undefined,
  phaseOverrides?: ProgramPhaseOverrides | null,
  fromIndex = 0,
  opts?: { activeIndex?: number; intoSec?: number; resetToBase?: Program },
): Program {
  const hasPrimary = primaryTarget != null && Number.isFinite(primaryTarget) && primaryTarget > 0;
  const clampedPrimary = hasPrimary ? clampProgramTarget(p, primaryTarget) : null;
  const hasPhase = !!phaseOverrides && Object.keys(phaseOverrides).length > 0;
  const baseRef = opts?.resetToBase;
  if (clampedPrimary == null && !hasPhase && !baseRef) return p;

  const start = Math.max(0, fromIndex);
  const activeIdx = opts?.activeIndex ?? -1;
  const intoSec = opts?.intoSec ?? 0;

  return {
    ...p,
    segments: p.segments.map((g, i) => {
      if (i < start) return g;
      let next = g;
      const ov = phaseOverrides?.[g.kind];
      const baseDef = baseRef ? defaultPhaseSetpoint(baseRef, g.kind) : null;

      if (isPrimaryPhase(g.kind)) {
        if (!g.allOut) {
          const val = clampedPrimary ?? (baseDef?.target != null ? clampProgramTarget(p, baseDef.target) : null);
          if (val != null) {
            if (next.mph != null) next = { ...next, mph: val };
            else if (next.watts != null) next = { ...next, watts: val };
            else if (next.rpm != null) next = { ...next, rpm: val };
          }
        }
      } else if (!g.allOut) {
        const rawTgt = ov?.target != null && Number.isFinite(ov.target) && ov.target > 0
          ? ov.target
          : baseDef?.target;
        if (rawTgt != null) {
          const val = clampPhaseTarget(p, g.kind, rawTgt);
          if (next.mph != null) next = { ...next, mph: val };
          else if (next.watts != null) next = { ...next, watts: val };
          else if (next.rpm != null) next = { ...next, rpm: val };
        }
      }

      const rawInc = ov?.incline != null && Number.isFinite(ov.incline)
        ? ov.incline
        : baseDef?.incline;
      if (rawInc != null && (next.incline != null || next.mph != null)) {
        next = { ...next, incline: clampTreadIncline(rawInc) };
      }

      if (isEdgeDurationPhase(g.kind)) {
        const rawSec = ov?.seconds != null && Number.isFinite(ov.seconds) && ov.seconds > 0
          ? ov.seconds
          : baseDef?.seconds;
        if (rawSec != null) {
          let sec = clampEdgeDuration(rawSec);
          if (i === activeIdx && intoSec > 0) {
            sec = Math.max(sec, Math.ceil(intoSec) + 5);
          }
          next = { ...next, seconds: sec };
        }
      }

      return next;
    }),
  };
}

export function applyProgramTarget(p: Program, target: number | null | undefined, fromIndex = 0): Program {
  return applyProgramPhaseOverrides(p, target, null, fromIndex);
}

export function formatProgramTarget(p: Program, target: number): string {
  const isTread = p.equipment === 'treadmill' || p.segments.some((g) => g.mph != null);
  if (isTread) {
    const v = Math.round(target * 10) / 10;
    return `${v.toFixed(1)} mph · ${fmtPace(3600 / v)}/mi`;
  }
  const isSpin = p.equipment === 'spin' || p.segments.some((g) => g.watts != null);
  const rounded = Math.round(target);
  return isSpin ? `${rounded} W` : `${rounded} RPM (${Math.round(wattsForRpm(rounded))} W)`;
}

/** Formats the live HUD trim-bar summary from `sessionTarget` (not frozen Rep 1). */
export function formatHudTrimLabel(
  p: Program,
  sessionTarget: number | null,
  initialTarget: number | null,
): string {
  if (sessionTarget == null || !Number.isFinite(sessionTarget)) return '';
  const ref = p.segments.find((g) => (g.kind === 'work' || g.kind === 'steady') && !g.allOut);
  if (!ref) return '';
  if (ref.mph != null) {
    const mph = Math.round(sessionTarget * 10) / 10;
    const delta = initialTarget != null ? Math.round((mph - initialTarget) * 10) / 10 : 0;
    const deltaTxt = delta ? ` (${delta > 0 ? '+' : '−'}${Math.abs(delta).toFixed(1)})` : '';
    return `${mph.toFixed(1)} mph · ${fmtPace(3600 / mph)}${deltaTxt} ▾`;
  }
  if (ref.watts != null) {
    const w = Math.round(sessionTarget);
    const delta = initialTarget != null ? w - Math.round(initialTarget) : 0;
    const deltaTxt = delta ? ` (${delta > 0 ? '+' : '−'}${Math.abs(delta)} W)` : '';
    return `WORK ${w} W · ERG${deltaTxt} ▾`;
  }
  if (ref.rpm != null) {
    const rpm = Math.round(sessionTarget);
    const watts = Math.round(wattsForRpm(rpm));
    const delta = initialTarget != null ? rpm - Math.round(initialTarget) : 0;
    const deltaTxt = delta ? ` (${delta > 0 ? '+' : '−'}${Math.abs(delta)} RPM)` : '';
    return `WORK ${fmtRpm(rpm)} RPM · ${watts} W${deltaTxt} ▾`;
  }
  return '';
}

export function scaleSpinTargetsForFtp(ftp: number): Record<string, number> {
  const out: Record<string, number> = {};
  if (!Number.isFinite(ftp) || ftp <= 0) return out;
  for (const p of SPIN_PROGRAMS) {
    if (p.zone !== 'Z2' && p.zone !== 'Z5') continue;
    const def = defaultProgramTarget(p);
    if (def == null) continue;
    const raw = def * (ftp / BASE_FTP);
    const val = p.zone === 'Z5' ? Math.round(raw / 5) * 5 : Math.round(raw);
    out[p.id] = clampProgramTarget(p, val);
  }
  return out;
}

export interface RelatedTargetUpdate {
  programId: string;
  shortLabel: string;
  currentTarget: number;
  nextTarget: number;
}

export interface ProgressionAdvice {
  kind: 'adopt' | 'bump' | 'ease' | 'hold';
  programId: string;
  currentTarget: number;
  nextTarget: number;
  currentLabel: string;
  nextLabel: string;
  reason: string;
  defaultApply: boolean;
  /** Optional sibling AirBike Z5 target calibrations derived from HR/duration history. */
  relatedTargets?: RelatedTargetUpdate[];
}

export function evaluateCardioProgression(args: {
  program: Program;
  storedTarget: number;
  sessionTarget: number;
  elapsedSec: number;
  totalPlannedSec: number;
  z5Seconds: number;
  maxHr: number;
  hrMax: number;
  rpe: number;
}): ProgressionAdvice | null {
  const { program: p, storedTarget, sessionTarget, elapsedSec, totalPlannedSec, z5Seconds, maxHr, hrMax, rpe } = args;
  if (p.zone !== 'Z5' && p.zone !== 'Z2') return null;
  if (defaultProgramTarget(p) == null || totalPlannedSec <= 0 || elapsedSec < totalPlannedSec * 0.5) return null;
  const isTread = p.equipment === 'treadmill' || p.segments.some((g) => g.mph != null);
  const isSpin = p.equipment === 'spin' || p.segments.some((g) => g.watts != null);
  const step = isTread ? 0.2 : isSpin ? 5 : 1;
  const unit = isTread ? 'mph' : isSpin ? 'W' : 'RPM';
  const currentLabel = formatProgramTarget(p, storedTarget);

  if (sessionTarget !== storedTarget) {
    const nextTarget = clampProgramTarget(p, sessionTarget);
    const nextLabel = formatProgramTarget(p, nextTarget);
    return {
      kind: 'adopt',
      programId: p.id,
      currentTarget: storedTarget,
      nextTarget,
      currentLabel,
      nextLabel,
      reason: `You finished at ${nextLabel} — save as your new target`,
      defaultApply: true,
    };
  }

  if (p.zone === 'Z5' && elapsedSec >= totalPlannedSec * 0.8 && maxHr > 0 && hrMax > 0) {
    const cap = isTread ? 10.0 : isSpin ? 450 : 68;
    const floor = isTread ? 2.0 : isSpin ? 100 : 42;
    const roundT = (v: number) => (isTread ? Math.round(v * 10) / 10 : v);
    const underCooked =
      (rpe <= 6 && (z5Seconds < 210 || maxHr < Math.round(hrMax * 0.92)))
      || (rpe <= 7 && z5Seconds < 120 && maxHr < Math.round(hrMax * 0.91));
    if (underCooked) {
      const nextTarget = Math.min(cap, roundT(storedTarget + step));
      if (nextTarget > storedTarget) {
        const nextLabel = formatProgramTarget(p, nextTarget);
        return {
          kind: 'bump',
          programId: p.id,
          currentTarget: storedTarget,
          nextTarget,
          currentLabel,
          nextLabel,
          reason: `Z5 bank ${fmtDur(z5Seconds)} (peak ${Math.round(maxHr)} bpm, RPE ${rpe}) — bump +${step} ${unit} next time`,
          defaultApply: true,
        };
      }
    }

    const redlined = rpe >= 9 && (rpe === 10 || maxHr >= Math.round(hrMax * 0.97));
    if (redlined) {
      const nextTarget = Math.max(floor, roundT(storedTarget - step));
      if (nextTarget < storedTarget) {
        const nextLabel = formatProgramTarget(p, nextTarget);
        return {
          kind: 'ease',
          programId: p.id,
          currentTarget: storedTarget,
          nextTarget,
          currentLabel,
          nextLabel,
          reason: `Very hard (peak ${Math.round(maxHr)} bpm, RPE ${rpe}) — optionally ease −${step} ${unit}`,
          defaultApply: false,
        };
      }
    }

    return {
      kind: 'hold',
      programId: p.id,
      currentTarget: storedTarget,
      nextTarget: storedTarget,
      currentLabel,
      nextLabel: currentLabel,
      reason: `Z5 bank ${fmtDur(z5Seconds)} · RPE ${rpe} — target dialed in`,
      defaultApply: false,
    };
  }

  return null;
}

export function resolveProgram(
  p: Program,
  ftp = BASE_FTP,
  offsetWatts = 0,
  storedTargets?: Record<string, number> | null,
): Program {
  const stored = storedTargets?.[p.id];
  if (typeof stored === 'number' && Number.isFinite(stored) && stored > 0 && offsetWatts === 0) {
    return applyProgramTarget(p, stored);
  }
  if ((p.zone !== 'Z5' && p.zone !== 'Z2') || (ftp === BASE_FTP && offsetWatts === 0)) return p;
  return {
    ...p,
    segments: p.segments.map((g) => {
      if (g.watts != null) {
        if (g.kind === 'work' || g.kind === 'steady') {
          return { ...g, watts: Math.max(50, Math.round(g.watts * (ftp / BASE_FTP)) + offsetWatts) };
        }
        if (ftp === BASE_FTP) return g;
        return { ...g, watts: Math.max(50, Math.round(g.watts * (ftp / BASE_FTP))) };
      }
      if (g.rpm == null || g.allOut) return g;
      if (g.kind === 'work' || g.kind === 'steady') {
        const w = Math.max(50, Math.round(wattsForRpm(g.rpm) * (ftp / BASE_FTP)) + offsetWatts);
        return { ...g, rpm: Math.min(85, Math.max(30, Math.round(rpmForWatts(w)))) };
      }
      if (ftp === BASE_FTP) return g;
      const w = wattsForRpm(g.rpm) * (ftp / BASE_FTP);
      return { ...g, rpm: Math.min(48, Math.max(36, Math.round(rpmForWatts(w)))) };
    }),
  };
}

export const programById = (id: string | null | undefined): Program | undefined =>
  CUSTOM_PROGRAMS.find((p) => p.id === id)
  ?? PROGRAMS.find((p) => p.id === id)
  ?? SPIN_PROGRAMS.find((p) => p.id === id)
  ?? TREADMILL_PROGRAMS.find((p) => p.id === id);

export const totalSeconds = (p: Program): number => p.segments.reduce((a, g) => a + g.seconds, 0);
export const workSeconds = (p: Program): number =>
  p.segments.filter((g) => g.kind === 'work').reduce((a, g) => a + g.seconds, 0);

/** Planned total distance in miles from segment speeds & durations (0 for non-treadmill or open freestyle). */
export function plannedDistanceMiles(p: Pick<Program, 'segments'>): number {
  let mi = 0;
  for (const g of p.segments) {
    if (g.mph != null && g.mph > 0 && g.seconds > 0) {
      mi += (g.seconds * g.mph) / 3600;
    }
  }
  return mi;
}

/** Remaining planned distance in miles from the active segment index and elapsed seconds into that segment. */
export function remainingDistanceMiles(segs: Segment[], activeIndex: number, intoSec: number): number {
  if (!segs.length) return 0;
  if (activeIndex < 0) return plannedDistanceMiles({ segments: segs });
  if (activeIndex >= segs.length) return 0;
  let mi = 0;
  const cur = segs[activeIndex];
  if (cur.mph != null && cur.mph > 0 && cur.seconds > 0) {
    const remSec = Math.max(0, cur.seconds - Math.max(0, intoSec));
    mi += (remSec * cur.mph) / 3600;
  }
  for (let i = activeIndex + 1; i < segs.length; i++) {
    const g = segs[i];
    if (g.mph != null && g.mph > 0 && g.seconds > 0) {
      mi += (g.seconds * g.mph) / 3600;
    }
  }
  return mi;
}

export function fmtMiles(mi: number, approx = false): string {
  return `${approx ? '~' : ''}${mi.toFixed(2)} mi`;
}

/** Planned distance in miles for a program ID after applying saved user targets & phase overrides. */
export function effectivePlannedDistanceMiles(
  programId: string | null | undefined,
  storedTargets?: Record<string, number>,
  storedPhaseOverrides?: Record<string, ProgramPhaseOverrides>,
): number {
  const raw = programById(programId);
  if (!raw || raw.segments.length === 0) return 0;
  const resolved = applyProgramPhaseOverrides(
    raw,
    effectiveProgramTarget(raw, storedTargets),
    storedPhaseOverrides?.[raw.id],
  );
  return plannedDistanceMiles(resolved);
}

/** Single-line overview header shared by Phone HUD and TV Cardio Wallboard. */
export function formatProgramOverview(p: Program): string {
  const total = totalSeconds(p);
  const work = workSeconds(p);
  const distMi = plannedDistanceMiles(p);
  if (distMi > 0) {
    return `${fmtMiles(distMi, true)} · ${fmtDur(total)}${work ? ` · ${fmtDur(work)} work` : ''}`;
  }
  return `${fmtDur(total)} total${work ? ` · ${fmtDur(work)} work` : ''}`;
}

export const targetWatts = (g: Segment): number | null => {
  if (g.watts != null) return Math.round(g.watts);
  return g.rpm == null ? null : Math.round(wattsForRpm(g.rpm));
};

export function fmtDur(sec: number): string {
  const m = Math.floor(sec / 60);
  const r = Math.round(sec % 60);
  return `${m}:${String(r).padStart(2, '0')}`;
}

export interface ProgramPhaseSummary {
  kind: PhaseKind;
  label: string;
  count: number;
  seconds: number;
  gateMaxSec: number | null;
  durationText: string;
  targetText: string;
  editable: boolean;
  primary: boolean;
  targetValue: number | null;
  incline: number | null;
  canEditDuration: boolean;
}

/** Condenses a program's segment timeline into chronological phase setpoint rows for inspection. */
export function summarizeProgramPhases(p: Program, opts?: { hrGated?: boolean }): ProgramPhaseSummary[] {
  const hrGated = !!opts?.hrGated;
  const rows: ProgramPhaseSummary[] = [];
  const byKey = new Map<string, ProgramPhaseSummary>();
  for (const g of p.segments) {
    const gateMax = hrGated && g.gate ? g.gate.maxSec : null;
    const key = [g.kind, g.label, g.seconds, g.rpm ?? '', g.watts ?? '', g.mph ?? '', g.incline ?? '', g.allOut ? '1' : '0', gateMax ?? ''].join('|');
    const existing = byKey.get(key);
    if (existing) {
      existing.count += 1;
      existing.durationText = formatPhaseDuration(existing.count, existing.seconds, existing.gateMaxSec);
      continue;
    }
    const targetValue = segmentTargetValue(g);
    const incline = g.incline != null ? Math.round(g.incline * 2) / 2 : (g.mph != null ? 0 : null);
    const canEditDuration = isEdgeDurationPhase(g.kind);
    const primary = isPrimaryPhase(g.kind) && !g.allOut;
    const row: ProgramPhaseSummary = {
      kind: g.kind,
      label: g.label,
      count: 1,
      seconds: g.seconds,
      gateMaxSec: gateMax,
      durationText: formatPhaseDuration(1, g.seconds, gateMax),
      targetText: formatPhaseTarget(g),
      editable: !g.allOut && (targetValue != null || incline != null || canEditDuration),
      primary,
      targetValue,
      incline,
      canEditDuration,
    };
    byKey.set(key, row);
    rows.push(row);
  }
  return rows;
}

function formatPhaseDuration(count: number, seconds: number, gateMaxSec: number | null): string {
  const base = gateMaxSec && gateMaxSec > seconds
    ? `${fmtDur(seconds)}–${fmtDur(gateMaxSec)}`
    : fmtDur(seconds);
  return count > 1 ? `${count} × ${base}` : base;
}

function formatPhaseTarget(g: Segment): string {
  if (g.mph != null) {
    return `${g.mph.toFixed(1)} mph${g.incline != null ? ` · ${g.incline.toFixed(1)}%` : ''}`;
  }
  if (g.watts != null) {
    return `${Math.round(g.watts)} W${g.rpm != null ? ` · ~${fmtRpm(g.rpm)} RPM` : ''}`;
  }
  if (g.rpm == null) return 'Full rest';
  if (g.allOut) return `${fmtRpm(g.rpm)}+ RPM · all out`;
  return `${fmtRpm(g.rpm)} RPM · ${targetWatts(g) ?? 0} W`;
}

export function countWorkReps(p: Program): number {
  let n = 0;
  for (const g of p.segments) if (g.kind === 'work') n++;
  return n;
}

export function canAdjustProgramReps(p: Program): boolean {
  return countWorkReps(p) >= 2;
}

export function repBounds(
  p: Program,
  defaultReps: number,
  activeIndex: number,
  ready: boolean,
): { curReps: number; minReps: number; maxReps: number } {
  const curReps = countWorkReps(p);
  const doneOrActive = ready
    ? 0
    : p.segments.slice(0, Math.max(0, activeIndex) + 1).filter((g) => g.kind === 'work').length;
  const minReps = Math.max(1, doneOrActive);
  const maxReps = Math.max(curReps, defaultReps + (defaultReps >= 8 ? 8 : 4));
  return { curReps, minReps, maxReps };
}

export function formatHudRepLabel(
  reps: number,
  defaultReps: number,
): { main: string; delta: string; text: string } {
  const main = `${reps} ${reps === 1 ? 'REP' : 'REPS'}`;
  const d = reps - defaultReps;
  const delta = d > 0 ? `+${d} REP` : d < 0 ? `−${Math.abs(d)} REP` : '';
  return { main, delta, text: delta ? `${main} · ${delta}` : main };
}

const cloneSeg = (g: Segment): Segment => ({
  ...g,
  ...(g.gate ? { gate: { ...g.gate } } : {}),
});

function renumberRepTags(segs: Segment[]): Segment[] {
  const totalWork = segs.filter((g) => g.kind === 'work').length;
  const isBillat = segs.some((g) => g.tag && /^SET \d+\/\d+ - REP \d+\/\d+/.test(g.tag));
  if (isBillat) {
    const restIdx = segs.findIndex((g) => g.kind === 'rest');
    if (restIdx >= 0) {
      const set2Count = segs.slice(restIdx + 1).filter((g) => g.kind === 'work').length;
      let r = 0;
      return segs.map((g, i) => {
        if (i <= restIdx || g.kind !== 'work') return g;
        r++;
        return { ...g, tag: `SET 2/2 - REP ${r}/${set2Count}` };
      });
    }
    let r = 0;
    return segs.map((g) => {
      if (g.kind !== 'work') return g;
      r++;
      return { ...g, tag: `SET 1/1 - REP ${r}/${totalWork}` };
    });
  }

  const isRounds = segs.some((g) => g.tag && /^ROUND \d+\/\d+/.test(g.tag));
  const prefix = isRounds ? 'ROUND' : 'REP';
  let curRep = 0;
  return segs.map((g) => {
    if (g.kind === 'work') {
      curRep++;
      return g.tag && /^(?:REP|ROUND) \d+\/\d+/.test(g.tag)
        ? { ...g, tag: `${prefix} ${curRep}/${totalWork}` }
        : g;
    }
    if (g.kind === 'rest' && g.tag && /^(?:REP|ROUND) \d+\/\d+/.test(g.tag)) {
      return { ...g, tag: `${prefix} ${Math.max(1, curRep)}/${totalWork}` };
    }
    return g;
  });
}

export function adjustProgramReps(
  p: Program,
  delta: 1 | -1,
  opts: { activeIndex: number; intoSec: number; ready: boolean; defaultReps: number },
): { program: Program; reps: number; changed: boolean } {
  const bounds = repBounds(p, opts.defaultReps, opts.activeIndex, opts.ready);
  if (!canAdjustProgramReps(p) && !(bounds.curReps === 1 && delta === 1)) {
    return { program: p, reps: bounds.curReps, changed: false };
  }
  if (delta === 1 && bounds.curReps >= bounds.maxReps) {
    return { program: p, reps: bounds.curReps, changed: false };
  }
  if (delta === -1 && bounds.curReps <= bounds.minReps) {
    return { program: p, reps: bounds.curReps, changed: false };
  }

  const segs = p.segments.map(cloneSeg);
  let lastWorkIdx = -1;
  for (let i = segs.length - 1; i >= 0; i--) {
    if (segs[i].kind === 'work') { lastWorkIdx = i; break; }
  }
  if (lastWorkIdx < 0) return { program: p, reps: bounds.curReps, changed: false };

  const last = segs[segs.length - 1];
  const hasCooldown = last?.kind === 'cooldown';
  const isRepeatBeforeCd = hasCooldown && lastWorkIdx === segs.length - 2;
  const isGallowayBeforeCd = hasCooldown && segs.length >= 3 && segs[segs.length - 2].kind === 'rest' && lastWorkIdx === segs.length - 3;

  if (delta === 1) {
    const workTpl = cloneSeg(segs[lastWorkIdx]);
    if (isRepeatBeforeCd) {
      let recSrc: Segment | undefined;
      for (let i = lastWorkIdx - 1; i >= 0; i--) {
        if (segs[i].kind === 'float' || segs[i].kind === 'rest') { recSrc = segs[i]; break; }
      }
      if (!recSrc) {
        const base = programById(p.id);
        recSrc = base?.segments.find((g) => g.kind === 'float' || g.kind === 'rest');
      }
      const recTpl: Segment = recSrc
        ? cloneSeg(recSrc)
        : {
            kind: 'rest',
            label: 'EASY SPIN',
            seconds: last.seconds,
            rpm: last.rpm,
            ...(last.watts != null ? { watts: last.watts } : {}),
            ...(last.mph != null ? { mph: last.mph } : {}),
            ...(last.incline != null ? { incline: last.incline } : {}),
          };
      if (!opts.ready && opts.activeIndex === segs.length - 1) {
        const minSec = Math.max(recTpl.seconds, Math.ceil(opts.intoSec) + 5);
        segs[opts.activeIndex] = {
          ...recTpl,
          seconds: minSec,
          ...(recTpl.gate ? { gate: { minSec, maxSec: Math.max(recTpl.gate.maxSec, minSec) } } : {}),
        };
        segs.push(workTpl, cloneSeg(last));
      } else {
        segs.splice(segs.length - 1, 0, recTpl, workTpl);
      }
    } else if (isGallowayBeforeCd) {
      const restTpl = cloneSeg(segs[lastWorkIdx + 1]);
      if (!opts.ready && opts.activeIndex === segs.length - 1) {
        const minSec = Math.max(segs[opts.activeIndex].seconds, Math.ceil(opts.intoSec) + 5);
        segs[opts.activeIndex] = {
          ...restTpl,
          seconds: minSec,
          ...(restTpl.gate ? { gate: { minSec, maxSec: Math.max(restTpl.gate.maxSec, minSec) } } : {}),
        };
        segs.push(workTpl, restTpl, cloneSeg(last));
      } else {
        segs.splice(segs.length - 1, 0, workTpl, restTpl);
      }
    } else {
      const restSrc = segs[lastWorkIdx + 1]?.kind === 'rest'
        ? segs[lastWorkIdx + 1]
        : segs.find((g) => g.kind === 'rest');
      if (restSrc) segs.push(workTpl, cloneSeg(restSrc));
      else segs.push(workTpl);
    }
  } else {
    if (!opts.ready && lastWorkIdx <= opts.activeIndex) {
      return { program: p, reps: bounds.curReps, changed: false };
    }
    if (isRepeatBeforeCd) {
      if (!opts.ready && opts.activeIndex === lastWorkIdx - 1) {
        // Active rest just before the final unstarted rep -> turn active block into Cool-down cleanly.
        const minSec = Math.max(last.seconds, Math.ceil(opts.intoSec) + 5);
        segs[opts.activeIndex] = { ...cloneSeg(last), seconds: minSec };
        segs.splice(lastWorkIdx, 2);
      } else if (lastWorkIdx >= 1 && (segs[lastWorkIdx - 1].kind === 'rest' || segs[lastWorkIdx - 1].kind === 'float')) {
        segs.splice(lastWorkIdx - 1, 2);
      } else {
        segs.splice(lastWorkIdx, 1);
      }
    } else if (isGallowayBeforeCd) {
      segs.splice(lastWorkIdx, 2);
    } else {
      const removeCount = segs[lastWorkIdx + 1]?.kind === 'rest' ? 2 : 1;
      segs.splice(lastWorkIdx, removeCount);
    }
  }

  const nextProgram: Program = { ...p, segments: renumberRepTags(segs) };
  return { program: nextProgram, reps: countWorkReps(nextProgram), changed: true };
}
