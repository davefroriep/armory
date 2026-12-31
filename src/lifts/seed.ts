import type { ExRow, Routine } from './types';

/**
 * Dave's 4 Phase 1 lifting days ("Armory Hybrid: Phase 1"). Seeded once when the device has no days
 * yet so tapping a planned Intervals.icu strength workout opens the right lifts straight away; once on
 * the device, they are ordinary user-editable days (nothing locked or forced).
 */
export const PHASE1_ROUTINES: Routine[] = [
  {
    id: 'day-lower-1',
    name: 'Lower 1',
    createdMs: 1,
    order: 0,
    items: [
      { exId: 'low-bar-squat', sets: 3, rx: { reps: '6–8', rpe: 7.5 } },
      { exId: 'smith-machine-romanian-deadlift', sets: 3, rx: { reps: '8–10', rpe: 7.5 } },
      { exId: 'standing-calf-raise', sets: 3, ss: true, rx: { reps: '12–15', rpe: 8 } },
      { exId: 'cable-crunch', sets: 3, rx: { reps: '12–15', rpe: 8 } },
    ],
  },
  {
    id: 'day-upper-1',
    name: 'Upper 1',
    createdMs: 2,
    order: 1,
    items: [
      { exId: 'triceps-isometric-hold', sets: 2, rx: { reps: '45s', rpe: 5 } },
      { exId: 'barbell-bench-press', sets: 3, ss: true, rx: { reps: '6–8', rpe: 7.5 } },
      { exId: 'smith-machine-row', sets: 3, rx: { reps: '10–12', rpe: 7.5 } },
      { exId: 'seated-dumbbell-shoulder-press', sets: 3, ss: true, rx: { reps: '8–10', rpe: 7.5 } },
      { exId: 'pull-up', sets: 3, rx: { reps: '6–10', rpe: 7.5 } },
      { exId: 'dumbbell-lateral-raise', sets: 3, ss: true, rx: { reps: '12–15', rpe: 8 } },
      { exId: 'cable-triceps-pushdown', sets: 3, rx: { reps: '12–15', rpe: '7–7.5' } },
    ],
  },
  {
    id: 'day-lower-2',
    name: 'Lower 2',
    createdMs: 3,
    order: 2,
    items: [
      { exId: 'deadlift', sets: 3, rx: { reps: '5–6', rpe: 7.5 } },
      { exId: 'smith-machine-bulgarian-split-squat', sets: 3, rx: { reps: '8–10', rpe: 7.5 } },
      { exId: 'standing-calf-raise', sets: 3, ss: true, rx: { reps: '12–15', rpe: 8 } },
      { exId: 'cable-crunch', sets: 3, rx: { reps: '12–15', rpe: 8 } },
    ],
  },
  {
    id: 'day-upper-2',
    name: 'Upper 2',
    createdMs: 4,
    order: 3,
    items: [
      { exId: 'triceps-isometric-hold', sets: 2, rx: { reps: '45s', rpe: 5 } },
      { exId: 'smith-machine-overhead-press', sets: 3, ss: true, rx: { reps: '8–10', rpe: 7.5 } },
      { exId: 'lat-pulldown', sets: 3, rx: { reps: '10–12', rpe: 7.5 } },
      { exId: 'chest-fly-machine', sets: 3, ss: true, rx: { reps: '12–15', rpe: 8 } },
      { exId: 'dumbbell-row', sets: 3, rx: { reps: '10–12', rpe: 7.5 } },
      { exId: 'rear-delt-fly', sets: 3, ss: true, rx: { reps: '12–15', rpe: 8 } },
      { exId: 'dumbbell-curl', sets: 3, rx: { reps: '10–12', rpe: 8 } },
    ],
  },
];

/**
 * Dave's 4 Phase 2 lifting days ("Armory Hybrid: Phase 2 → Tough Ruck Boston").
 * Single heavy crisp top set on Low Bar Squat, Barbell Bench Press, and Deadlift paired with
 * high-stimulus hypertrophy volume (RPE 8.5–9.5) and tendon-safe/nerve-smart arm progression.
 */
export const PHASE2_ROUTINES: Routine[] = [
  {
    id: 'day-p2-lower-1',
    name: 'P2 Lower 1',
    createdMs: 101,
    order: 4,
    items: [
      { exId: 'low-bar-squat', sets: 1, rx: { reps: '3–5', rpe: '7.5–8' } },
      { exId: 'barbell-back-squat', sets: 2, rx: { reps: '8–10', rpe: '8–8.5' } },
      { exId: 'lying-leg-curl', sets: 3, rx: { reps: '10–12', rpe: '9–9.5' } },
      { exId: 'leg-extension', sets: 3, rx: { reps: '12–15', rpe: '9–9.5' } },
      { exId: 'standing-calf-raise', sets: 2, ss: true, rx: { reps: '12–15', rpe: 9 } },
      { exId: 'cable-crunch', sets: 2, rx: { reps: '12–15', rpe: 9 } },
    ],
  },
  {
    id: 'day-p2-upper-1',
    name: 'P2 Upper 1',
    createdMs: 102,
    order: 5,
    items: [
      { exId: 'triceps-isometric-hold', sets: 2, rx: { reps: '45s', rpe: 5 } },
      { exId: 'barbell-bench-press', sets: 1, rx: { reps: '3–5', rpe: '7.5–8' } },
      { exId: 'smith-machine-incline-press', sets: 3, ss: true, rx: { reps: '8–10', rpe: '8.5–9' } },
      { exId: 'smith-machine-row', sets: 3, rx: { reps: '8–12', rpe: '8.5–9' } },
      { exId: 'chest-fly-machine', sets: 3, ss: true, rx: { reps: '12–15', rpe: '9–9.5' } },
      { exId: 'pull-up', sets: 2, rx: { reps: '8–12', rpe: '8.5–9' } },
      { exId: 'cable-lateral-raise', sets: 3, rx: { reps: '12–15', rpe: '9–9.5' } },
      { exId: 'cable-triceps-pushdown', sets: 2, ss: true, rx: { reps: '12–15', rpe: '7–7.5' } },
      { exId: 'cable-curl', sets: 2, rx: { reps: '10–12', rpe: '7.5–8' } },
    ],
  },
  {
    id: 'day-p2-lower-2',
    name: 'P2 Lower 2',
    createdMs: 103,
    order: 6,
    items: [
      { exId: 'deadlift', sets: 1, rx: { reps: '3–5', rpe: '7.5–8' } },
      { exId: 'smith-machine-romanian-deadlift', sets: 3, rx: { reps: '8–10', rpe: '8.5–9' } },
      { exId: 'smith-machine-bulgarian-split-squat', sets: 3, rx: { reps: '8–12', rpe: '8.5–9' } },
      { exId: 'lying-leg-curl', sets: 2, rx: { reps: '10–12', rpe: '9–9.5' } },
      { exId: 'standing-calf-raise', sets: 2, ss: true, rx: { reps: '12–15', rpe: 9 } },
      { exId: 'cable-crunch', sets: 2, rx: { reps: '12–15', rpe: 9 } },
    ],
  },
  {
    id: 'day-p2-upper-2',
    name: 'P2 Upper 2',
    createdMs: 104,
    order: 7,
    items: [
      { exId: 'triceps-isometric-hold', sets: 2, rx: { reps: '45s', rpe: 5 } },
      { exId: 'smith-machine-overhead-press', sets: 2, ss: true, rx: { reps: '8–10', rpe: 8.5 } },
      { exId: 'lat-pulldown', sets: 2, rx: { reps: '10–12', rpe: '8.5–9' } },
      { exId: 'chest-fly-machine', sets: 3, ss: true, rx: { reps: '12–15', rpe: '9–9.5' } },
      { exId: 'seated-cable-row', sets: 2, rx: { reps: '10–12', rpe: '8.5–9' } },
      { exId: 'dumbbell-lateral-raise', sets: 3, ss: true, rx: { reps: '12–15', rpe: '9–9.5' } },
      { exId: 'rear-delt-fly', sets: 2, rx: { reps: '12–15', rpe: '9–9.5' } },
      { exId: 'dumbbell-curl', sets: 2, ss: true, rx: { reps: '10–12', rpe: '7.5–8' } },
      { exId: 'cable-triceps-pushdown', sets: 2, rx: { reps: '12–15', rpe: '7–7.5' } },
    ],
  },
];

/** Dave's verified camera assignments across all 19 Phase 1 exercises (equal views, Rack Cam fallback). */
export const PHASE1_EXERCISE_CAMS: Record<string, string[]> = {
  'low-bar-squat': ['Rack Cam'],
  'smith-machine-romanian-deadlift': ['Smith Cam'],
  'standing-calf-raise': ['Smith Cam'],
  'cable-crunch': ['Rack Cam'],
  'triceps-isometric-hold': ['Rack Cam'],
  'barbell-bench-press': ['Rack Cam'],
  'smith-machine-row': ['Smith Cam'],
  'seated-dumbbell-shoulder-press': ['Rack Cam'],
  'pull-up': ['Smith Cam'],
  'dumbbell-lateral-raise': ['Rack Cam'],
  'cable-triceps-pushdown': ['Rack Cam'],
  deadlift: ['Rack Cam'],
  'bulgarian-split-squat': ['Smith Cam'],
  'smith-machine-bulgarian-split-squat': ['Smith Cam'],
  'smith-machine-overhead-press': ['Smith Cam'],
  'lat-pulldown': ['Rack Cam'],
  'chest-fly-machine': ['Fly Machine Cam'],
  'dumbbell-row': ['Rack Cam'],
  'rear-delt-fly': ['Rack Cam'],
  'dumbbell-curl': ['Rack Cam'],
};

/** Dave's verified camera assignments for newly added Phase 2 exercises. */
export const PHASE2_EXERCISE_CAMS: Record<string, string[]> = {
  'barbell-back-squat': ['Rack Cam'],
  'smith-machine-incline-press': ['Smith Cam'],
  'lying-leg-curl': ['Leg Machine Cam'],
  'leg-extension': ['Leg Machine Cam'],
  'cable-lateral-raise': ['Rack Cam'],
  'cable-curl': ['Rack Cam'],
  'seated-cable-row': ['Rack Cam'],
};

export const SEED_EX_ROWS: ExRow[] = Object.entries({
  ...PHASE1_EXERCISE_CAMS,
  ...PHASE2_EXERCISE_CAMS,
}).map(([id, cams]) => ({
  id,
  ...(id === 'triceps-isometric-hold' ? { restSec: 45 } : {}),
  cams: [...cams],
}));

/** Planned-event title -> matching day (e.g. "Strength Train — Wk 1 · Day 2 Upper 1" -> "Upper 1"). */
export function matchRoutineByTitle(title: string, routines: Routine[]): Routine | undefined {
  const n = title.toLowerCase();
  return routines
    .filter((r) => r.name.trim() && n.includes(r.name.toLowerCase()))
    .sort((a, b) => b.name.length - a.name.length)[0];
}
