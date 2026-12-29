import { bpmForRpm, wattsForRpm } from './airbikeCurve';
import { fmtPace } from './gps';
import { PHASE_COLOR, fmtDur, type Program, type Segment } from './programs';
import type { RunSourceMode } from '../types';
import type { Locate } from './timeline';

export type MetroMode = 'transitions' | 'whole';

export interface PacerConfig {
  mode: MetroMode;
  /** Seconds before a transition that the metronome starts (at the upcoming tempo). */
  lead: number;
  /** Seconds after a transition that the metronome keeps going. */
  tail: number;
  /** In "transitions" mode, stop early once cadence has been locked on target. */
  autoMute: boolean;
}

export interface PacerDecision {
  play: boolean;
  rpm: number | null;
  bpm: number | null;
}

const OFF: PacerDecision = { play: false, rpm: null, bpm: null };

/** Seconds before a ramp-up transition where slow-down warnings pause and the dual-target bar appears. */
export const RAMP_TRANSITION_SEC = 5;

/**
 * True when transitioning from a lower-intensity block (warm-up / rest / float) into a
 * higher-intensity interval (work / steady). Always false when leaving an effort block
 * into rest, float, or cool-down so rest metronome and ramp UI never fire during work.
 */
export function isRampUpTransition(cur: Segment | null, next: Segment | null): boolean {
  if (!cur || !next) return false;
  const curEffort = cur.kind === 'work' || cur.kind === 'steady';
  const nextRecovery = next.kind === 'rest' || next.kind === 'float' || next.kind === 'cooldown';
  if (curEffort && nextRecovery) return false;
  if (cur.mph != null || next.mph != null) {
    if (next.mph == null) return false;
    if (cur.mph == null) return true;
    return next.mph > cur.mph;
  }
  if (cur.watts != null || next.watts != null) {
    if (next.watts == null) return false;
    if (cur.watts == null) return true;
    return next.watts > cur.watts;
  }
  if (next.rpm == null) return false;
  if (cur.rpm == null) return true;
  return next.rpm > cur.rpm;
}

/**
 * Metronome tempo = 2 x target pedal RPM (one beat per leg stroke). Target RPM comes from the
 * program (and is exactly what the Assault curve maps to the target watts), so tempo, cadence and
 * wattage are one consistent number.
 */
export function pacerDecision(
  program: Program, loc: Locate, cfg: PacerConfig, enabled: boolean, lockedIn: boolean,
): PacerDecision {
  if (!enabled) return OFF;

  if (program.segments.length === 0) {
    // Free ride / goal programs: no transitions, so only "whole workout" mode makes sense.
    if (cfg.mode !== 'whole' || !program.paceRpm) return OFF;
    return { play: true, rpm: program.paceRpm, bpm: bpmForRpm(program.paceRpm) };
  }
  if (loc.complete || !loc.seg) return OFF;

  const rampUp = isRampUpTransition(loc.seg, loc.next);
  const inLead = rampUp && loc.next !== null && loc.remaining <= cfg.lead;
  // Boundary 0 (start of the workout) is not a transition: nothing to prepare for.
  const inTail = loc.index >= 1 && loc.into <= cfg.tail;

  const rpm = tempoRpm(loc.seg, loc.next, inLead);
  if (rpm == null) return OFF;

  if (cfg.mode === 'whole') return { play: true, rpm, bpm: bpmForRpm(rpm) };

  if (!(inLead || inTail)) return OFF;
  if (cfg.autoMute && lockedIn && inTail && !inLead) return OFF;
  return { play: true, rpm, bpm: bpmForRpm(rpm) };
}

function tempoRpm(cur: Segment, next: Segment | null, inLead: boolean): number | null {
  if (inLead && next && next.rpm != null) return next.rpm;
  return cur.rpm;
}

// ---------------------------------------------------------------- live cadence cues

export type CueLevel = 'idle' | 'ok' | 'warn' | 'bad';
export interface Cue {
  level: CueLevel;
  text: string;
  /** Fire the launch-overshoot chirp (first 15 s of an effort block). */
  chirp: boolean;
}

export const CORRIDOR_RPM = 1.5;
export const OVERSHOOT_RPM = 2.5;
export const CHIRP_RPM = 3.0;
const FLOAT_FLOOR_RPM = 35;

export const CORRIDOR_WATTS = 10;
export const OVERSHOOT_WATTS = 25;
export const CHIRP_WATTS = 35;
export const SPIN_LOW_CADENCE = 60;

export const CORRIDOR_MPH = 0.2;
export const OVERSHOOT_MPH = 0.4;

/** Live belt-speed cue for Horizon T101 Treadmill workouts. */
export function speedCueFor(seg: Segment | null, mph: number): Cue {
  const idle: Cue = { level: 'idle', text: '', chirp: false };
  if (!seg || seg.mph == null) return idle;
  if (mph < 0.4) return { level: 'warn', text: `START BELT (${seg.mph.toFixed(1)} MPH)`, chirp: false };
  const diff = mph - seg.mph;
  if (diff > OVERSHOOT_MPH) {
    return { level: 'bad', text: `+${diff.toFixed(1)} MPH TOO FAST — EASE OFF`, chirp: false };
  }
  if (diff < -CORRIDOR_MPH) {
    return { level: 'warn', text: `${Math.abs(diff).toFixed(1)} MPH UNDER — PICK UP`, chirp: false };
  }
  return { level: 'ok', text: 'PACE ON TARGET', chirp: false };
}

/** Treadmill speed cue during the 5-second red ramp-up countdown before a faster block. */
export function rampSpeedCueFor(cur: Segment | null, next: Segment | null, mph: number): Cue {
  if (!next || next.mph == null) return { level: 'idle', text: '', chirp: false };
  const hi = next.mph.toFixed(1);
  if (mph < 0.4) return { level: 'warn', text: `RAMP TO ${hi} MPH`, chirp: false };
  if (mph >= next.mph - CORRIDOR_MPH) return { level: 'ok', text: 'ON TARGET PACE', chirp: false };
  const lo = cur?.mph ?? null;
  if (lo != null && mph > lo + CORRIDOR_MPH) return { level: 'ok', text: `SPEEDING UP → ${hi} MPH`, chirp: false };
  return { level: 'ok', text: `RAMP → ${hi} MPH`, chirp: false };
}

/** Live wattage/cadence cue for Auto-ERG Spin Bike workouts (`SS2K_Tuner`). */
export function wattsCueFor(seg: Segment | null, w: number, cad: number, into: number): Cue {
  const idle: Cue = { level: 'idle', text: '', chirp: false };
  if (!seg || seg.watts == null) return idle;
  if (cad < 10) return { level: 'warn', text: 'START PEDALING', chirp: false };
  if (seg.kind === 'work' && cad < SPIN_LOW_CADENCE) {
    return { level: 'warn', text: `SPIN FASTER (${seg.rpm ?? 85} RPM)`, chirp: false };
  }
  const diff = w - seg.watts;
  const effort = seg.kind === 'work' || seg.kind === 'steady';
  if (diff > OVERSHOOT_WATTS) {
    return { level: 'bad', text: `+${Math.round(diff)} W TOO HOT — EASE OFF`, chirp: effort && diff > CHIRP_WATTS && into <= 15 };
  }
  if (diff < -15) return { level: 'warn', text: `${Math.round(seg.watts - w)} W UNDER — PUSH`, chirp: false };
  if (Math.abs(diff) <= CORRIDOR_WATTS) return { level: 'ok', text: 'ERG ON TARGET', chirp: false };
  return { level: 'ok', text: 'ON TARGET', chirp: false };
}

export function cueFor(seg: Segment | null, cad: number, into: number): Cue {
  const idle: Cue = { level: 'idle', text: '', chirp: false };
  if (!seg || seg.rpm == null) return idle;
  if (cad < 5) return { level: 'warn', text: seg.kind === 'float' ? 'KEEP FAN SPINNING' : 'START PEDALING', chirp: false };

  if (seg.allOut) {
    return cad >= seg.rpm ? { level: 'ok', text: 'ALL OUT', chirp: false } : { level: 'warn', text: `PUSH — ${seg.rpm}+ RPM`, chirp: false };
  }
  if (seg.kind === 'float' && cad < FLOAT_FLOOR_RPM) {
    return { level: 'warn', text: `KEEP FAN SPINNING (${seg.rpm} RPM)`, chirp: false };
  }
  const diff = cad - seg.rpm;
  const effort = seg.kind === 'work' || seg.kind === 'steady';
  if (diff > OVERSHOOT_RPM) {
    const excess = Math.round(wattsForRpm(cad) - wattsForRpm(seg.rpm));
    return { level: 'bad', text: `+${excess} W TOO HOT — EASE OFF`, chirp: effort && diff > CHIRP_RPM && into <= 15 };
  }
  if (diff < -CORRIDOR_RPM) return { level: 'warn', text: 'PICK IT UP', chirp: false };
  return { level: 'ok', text: 'ON TARGET', chirp: false };
}

/** Work-block HR ceiling (fraction of HRmax): past it the effort is too hot for a repeatable VO2 session. */
export const HR_CEILING = 0.96;

/** Extra cue on top of the cadence cue: HR too high on a work block, or recovery progress on a gated rest. */
export function hrCue(seg: Segment | null, hr: number, hrMax: number, gateLimit: number | null): Cue | null {
  if (!seg || hr <= 0) return null;
  if (seg.gate && gateLimit != null) {
    return hr <= gateLimit
      ? { level: 'ok', text: `HR ${hr} · RECOVERED`, chirp: false }
      : { level: 'warn', text: `HR ${hr} → ${gateLimit} · EASY SPIN`, chirp: false };
  }
  if (seg.kind === 'work' && !seg.allOut && hr >= HR_CEILING * hrMax) {
    return { level: 'bad', text: `HR ${Math.round((hr / hrMax) * 100)}% — EASE OFF`, chirp: false };
  }
  return null;
}

/**
 * Cadence cue during the 5-second red ramp-up countdown before a higher-intensity interval.
 * Strictly blocks all "TOO HOT / EASE OFF" slow-down warnings and chirps so ramping early feels clean.
 */
export function rampCueFor(cur: Segment | null, next: Segment | null, cad: number): Cue {
  if (!next || next.rpm == null) return { level: 'idle', text: '', chirp: false };
  const hi = Math.round(next.rpm);
  const lo = cur?.rpm ?? null;
  if (cad < 5) return { level: 'warn', text: `RAMP TO ${hi}${next.allOut ? '+' : ''} RPM`, chirp: false };
  if (next.allOut) {
    return cad >= next.rpm
      ? { level: 'ok', text: 'ON WORK TARGET', chirp: false }
      : { level: 'ok', text: `RAMP → ${hi}+ RPM`, chirp: false };
  }
  if (cad >= next.rpm - CORRIDOR_RPM) return { level: 'ok', text: 'ON WORK TARGET', chirp: false };
  if (lo != null && cad < lo - CORRIDOR_RPM) return { level: 'warn', text: `RAMP → ${hi} RPM`, chirp: false };
  if (lo != null && cad > lo + CORRIDOR_RPM) return { level: 'ok', text: `RAMPING → ${hi} RPM`, chirp: false };
  return { level: 'ok', text: `RAMP → ${hi} RPM`, chirp: false };
}

/**
 * Spin ERG wattage cue during the 5-second red ramp-up countdown before a higher-intensity interval.
 * Never complains about ramping early.
 */
export function rampWattsCueFor(cur: Segment | null, next: Segment | null, w: number, cad: number): Cue {
  if (!next || next.watts == null) return { level: 'idle', text: '', chirp: false };
  const hi = Math.round(next.watts);
  if (cad < 10) return { level: 'warn', text: `RAMP TO ${hi} W`, chirp: false };
  if (w >= next.watts - CORRIDOR_WATTS) return { level: 'ok', text: 'ON WORK TARGET', chirp: false };
  const lo = cur?.watts ?? null;
  if (lo != null && w > lo + CORRIDOR_WATTS) return { level: 'ok', text: `RAMPING → ${hi} W`, chirp: false };
  return { level: 'ok', text: `RAMP → ${hi} W`, chirp: false };
}

export interface GaugeModel {
  off: boolean;
  ramp: boolean;
  zoneLeftPct: number;
  zoneWidthPct: number;
  hiZoneLeftPct: number;
  hiZoneWidthPct: number;
  loMarkPct: number | null;
  loLabel: string;
  hiMarkPct: number | null;
  hiLabel: string;
  needlePct: number;
}

const clampPct = (v: number, lo: number, hi: number): number =>
  Math.min(100, Math.max(0, ((v - lo) / Math.max(0.001, hi - lo)) * 100));

/**
 * Computes percentage geometry for the center cadence/wattage bar.
 * In normal mode, centers the current segment target at 50%.
 * During the 5-second ramp-up transition (`inRampTransition`), shows the rest target on the low end
 * and the upcoming higher-intensity target on the high end with a shaded ramp bridge between them.
 */
export function computeGaugeModel(
  seg: Segment | null,
  next: Segment | null,
  cad: number,
  w: number,
  inRampTransition: boolean,
  mph = 0,
): GaugeModel {
  if (inRampTransition && seg && next && isRampUpTransition(seg, next)) {
    if (next.mph != null) {
      const highTgt = Math.round(next.mph * 10) / 10;
      const hasLow = seg.mph != null;
      const lowTgt = hasLow ? Math.round(seg.mph! * 10) / 10 : Math.max(1.5, highTgt - 2.0);
      const span = Math.max(0.8, highTgt - lowTgt);
      const pad = Math.max(0.5, span * 0.28);
      const lo = lowTgt - pad;
      const hi = highTgt + pad;
      const zl = clampPct(lowTgt - CORRIDOR_MPH, lo, hi);
      const zh = clampPct(highTgt + CORRIDOR_MPH, lo, hi);
      const hzl = clampPct(highTgt - CORRIDOR_MPH, lo, hi);
      const hzh = clampPct(highTgt + CORRIDOR_MPH, lo, hi);
      return {
        off: false,
        ramp: true,
        zoneLeftPct: zl,
        zoneWidthPct: Math.max(0, zh - zl),
        hiZoneLeftPct: hzl,
        hiZoneWidthPct: Math.max(0, hzh - hzl),
        loMarkPct: clampPct(lowTgt, lo, hi),
        loLabel: hasLow ? lowTgt.toFixed(1) : 'REST',
        hiMarkPct: clampPct(highTgt, lo, hi),
        hiLabel: highTgt.toFixed(1),
        needlePct: clampPct(mph, lo, hi),
      };
    }
    if (next.watts != null) {
      const highTgt = Math.round(next.watts);
      const hasLow = seg.watts != null;
      const lowTgt = hasLow ? Math.round(seg.watts!) : Math.max(50, highTgt - 100);
      const span = Math.max(30, highTgt - lowTgt);
      const pad = Math.max(20, Math.round(span * 0.28));
      const lo = lowTgt - pad;
      const hi = highTgt + pad;
      const zl = clampPct(lowTgt - CORRIDOR_WATTS, lo, hi);
      const zh = clampPct(highTgt + CORRIDOR_WATTS, lo, hi);
      const hzl = clampPct(highTgt - CORRIDOR_WATTS, lo, hi);
      const hzh = clampPct(highTgt + CORRIDOR_WATTS, lo, hi);
      return {
        off: false,
        ramp: true,
        zoneLeftPct: zl,
        zoneWidthPct: Math.max(0, zh - zl),
        hiZoneLeftPct: hzl,
        hiZoneWidthPct: Math.max(0, hzh - hzl),
        loMarkPct: clampPct(lowTgt, lo, hi),
        loLabel: hasLow ? `${lowTgt}W` : 'REST',
        hiMarkPct: clampPct(highTgt, lo, hi),
        hiLabel: `${highTgt}W`,
        needlePct: clampPct(w, lo, hi),
      };
    }
    if (next.rpm != null) {
      const highTgt = Math.round(next.rpm);
      const hasLow = seg.rpm != null;
      const lowTgt = hasLow ? Math.round(seg.rpm!) : Math.max(25, Math.min(35, highTgt - 15));
      const span = Math.max(8, highTgt - lowTgt);
      const pad = Math.max(5, Math.round(span * 0.28));
      const lo = lowTgt - pad;
      const hi = next.allOut ? highTgt + Math.max(12, pad) : highTgt + pad;
      const zl = clampPct(lowTgt - CORRIDOR_RPM, lo, hi);
      const zh = next.allOut ? 100 : clampPct(highTgt + CORRIDOR_RPM, lo, hi);
      const hzl = next.allOut ? clampPct(highTgt, lo, hi) : clampPct(highTgt - CORRIDOR_RPM, lo, hi);
      const hzh = next.allOut ? 100 : clampPct(highTgt + CORRIDOR_RPM, lo, hi);
      return {
        off: false,
        ramp: true,
        zoneLeftPct: zl,
        zoneWidthPct: Math.max(0, zh - zl),
        hiZoneLeftPct: hzl,
        hiZoneWidthPct: Math.max(0, hzh - hzl),
        loMarkPct: clampPct(lowTgt, lo, hi),
        loLabel: hasLow ? String(lowTgt) : 'REST',
        hiMarkPct: clampPct(highTgt, lo, hi),
        hiLabel: `${highTgt}${next.allOut ? '+' : ''}`,
        needlePct: clampPct(cad, lo, hi),
      };
    }
  }

  if (!seg || (seg.watts == null && seg.rpm == null && seg.mph == null)) {
    return {
      off: true, ramp: false, zoneLeftPct: 0, zoneWidthPct: 0, hiZoneLeftPct: 0, hiZoneWidthPct: 0,
      loMarkPct: null, loLabel: '', hiMarkPct: null, hiLabel: '', needlePct: 50,
    };
  }

  if (seg.mph != null) {
    const lo = seg.mph - 1.5;
    const hi = seg.mph + 1.5;
    const zl = clampPct(seg.mph - CORRIDOR_MPH, lo, hi);
    const zh = clampPct(seg.mph + CORRIDOR_MPH, lo, hi);
    return {
      off: false, ramp: false, zoneLeftPct: zl, zoneWidthPct: zh - zl, hiZoneLeftPct: 0, hiZoneWidthPct: 0,
      loMarkPct: null, loLabel: '', hiMarkPct: null, hiLabel: '', needlePct: clampPct(mph, lo, hi),
    };
  }

  if (seg.watts != null) {
    const lo = seg.watts - 40;
    const hi = seg.watts + 40;
    const zl = clampPct(seg.watts - CORRIDOR_WATTS, lo, hi);
    const zh = clampPct(seg.watts + CORRIDOR_WATTS, lo, hi);
    return {
      off: false, ramp: false, zoneLeftPct: zl, zoneWidthPct: zh - zl, hiZoneLeftPct: 0, hiZoneWidthPct: 0,
      loMarkPct: null, loLabel: '', hiMarkPct: null, hiLabel: '', needlePct: clampPct(w, lo, hi),
    };
  }

  const rpm = seg.rpm!;
  const lo = seg.allOut ? rpm - 15 : rpm - 10;
  const hi = seg.allOut ? rpm + 25 : rpm + 10;
  const zl = seg.allOut ? clampPct(rpm, lo, hi) : clampPct(rpm - CORRIDOR_RPM, lo, hi);
  const zh = seg.allOut ? 100 : clampPct(rpm + CORRIDOR_RPM, lo, hi);
  return {
    off: false, ramp: false, zoneLeftPct: zl, zoneWidthPct: zh - zl, hiZoneLeftPct: 0, hiZoneWidthPct: 0,
    loMarkPct: null, loLabel: '', hiMarkPct: null, hiLabel: '', needlePct: clampPct(cad, lo, hi),
  };
}

export type SpinErgAction = 'set_erg' | 'release_erg' | 'clear_erg' | 'none';

/** Decides whether the Spin HUD should engage ERG, release an active ERG session, or clear a stale `live.mode === 1`. */
export function spinErgAction(args: {
  desiredW: number | null;
  lastErgMode: number | null;
  liveMode: number;
  msSinceLastCmd: number;
}): SpinErgAction {
  if (args.desiredW != null) return 'set_erg';
  if (args.lastErgMode === 1) return 'release_erg';
  if (args.liveMode === 1 && args.msSinceLastCmd > 2000) return 'clear_erg';
  return 'none';
}

export type TreadTransitionStage = 'idle' | 'prep' | 'now' | 'final';

export interface TreadHudModel {
  mphText: string;
  paceText: string;
  gradeText: string;
  gradeState: 'idle' | 'ok' | 'warn';
  statusText: string;
  statusLevel: CueLevel;
  blockProgressPct: number;
  nextStage: TreadTransitionStage;
  nextKicker: string;
  nextLabel: string;
  nextColor: string;
  nextMphText: string;
  nextDir: 'up' | 'down' | 'hold' | null;
  nextMetaText: string;
  nextGradeChanged: boolean;
}

/** Computes display state for the treadmill-native cockpit (Current Target Hero + Big Up Next / Transition Card). */
export function computeTreadHudModel(args: {
  shown: Segment | null;
  next: Segment | null;
  ready: boolean;
  running: boolean;
  paused: boolean;
  waitingOnHr: boolean;
  hrWait: boolean;
  into: number;
  shownLeft: number;
  segSeconds: number;
  mph: number;
  liveIncline: number;
  bikeFresh: boolean;
  runSource?: RunSourceMode;
}): TreadHudModel {
  const {
    shown, next, ready, running, paused, waitingOnHr, hrWait, into, shownLeft, segSeconds,
    mph, liveIncline, bikeFresh, runSource = 'smart',
  } = args;
  const mphText = shown?.mph != null ? shown.mph.toFixed(1) : '--';
  const paceText = shown?.mph != null && shown.mph > 0 ? `${fmtPace(3600 / shown.mph)} /mi` : '';

  let gradeText = '';
  let gradeState: 'idle' | 'ok' | 'warn' = 'idle';
  if (shown?.incline != null && runSource !== 'gps') {
    const tgt = shown.incline.toFixed(1);
    if (runSource === 'manual') {
      gradeText = `${tgt}% GRADE`;
      gradeState = 'ok';
    } else if (bikeFresh && Math.abs(liveIncline - shown.incline) >= 0.5) {
      gradeText = `SET ${tgt}% GRADE`;
      gradeState = 'warn';
    } else if (bikeFresh) {
      gradeText = `✓ ${tgt}% GRADE`;
      gradeState = 'ok';
    } else {
      gradeText = `${tgt}% GRADE`;
    }
  }

  const blockProgressPct = ready
    ? 0
    : hrWait
      ? 100
      : Math.min(100, Math.max(0, (into / Math.max(1, segSeconds)) * 100));

  let statusText = '';
  let statusLevel: CueLevel = 'idle';
  if (ready) {
    statusText = runSource === 'gps'
      ? 'OUTDOOR GPS'
      : runSource === 'manual'
        ? 'MANUAL TREAD'
        : (bikeFresh && mph >= 0.4 ? `BELT ${mph.toFixed(1)}` : 'START SPEED');
    statusLevel = 'idle';
  } else if (paused) {
    statusText = 'PAUSED';
    statusLevel = 'idle';
  } else if (runSource === 'manual') {
    statusText = 'PRESCRIBED';
    statusLevel = 'ok';
  } else if (!bikeFresh) {
    statusText = runSource === 'gps' ? 'ACQUIRING GPS' : 'NO POD';
    statusLevel = 'warn';
  } else if (
    running
    && !waitingOnHr
    && shownLeft <= 5
    && next?.mph != null
    && shown?.mph != null
    && next.mph > shown.mph + 0.05
  ) {
    statusLevel = 'ok';
    if (mph >= next.mph - CORRIDOR_MPH) statusText = 'ON NEXT PACE';
    else if (mph > shown.mph + CORRIDOR_MPH) statusText = 'RAMPING UP';
    else statusText = 'RAMP NOW';
  } else if (
    running
    && !waitingOnHr
    && shownLeft <= 5
    && next?.mph != null
    && shown?.mph != null
    && next.mph < shown.mph - 0.05
  ) {
    statusLevel = 'ok';
    if (mph <= next.mph + CORRIDOR_MPH) statusText = 'ON NEXT PACE';
    else if (mph < shown.mph - CORRIDOR_MPH) statusText = 'EASING DOWN';
    else statusText = '✓ ON PACE';
  } else if (shown?.mph != null) {
    if (mph < 0.4) {
      statusText = runSource === 'gps' ? 'START MOVING' : 'START BELT';
      statusLevel = 'warn';
    } else if (mph - shown.mph > OVERSHOOT_MPH) {
      statusText = `+${(mph - shown.mph).toFixed(1)} FAST`;
      statusLevel = 'bad';
    } else if (mph - shown.mph < -CORRIDOR_MPH) {
      statusText = `${Math.abs(mph - shown.mph).toFixed(1)} UNDER`;
      statusLevel = 'warn';
    } else {
      statusText = '✓ ON PACE';
      statusLevel = 'ok';
    }
  }

  if (!next) {
    return {
      mphText,
      paceText,
      gradeText,
      gradeState,
      statusText,
      statusLevel,
      blockProgressPct,
      nextStage: 'final',
      nextKicker: 'FINAL BLOCK',
      nextLabel: 'WORKOUT FINISH',
      nextColor: '#14b8a6',
      nextMphText: '',
      nextDir: null,
      nextMetaText: 'Cool down & finish strong',
      nextGradeChanged: false,
    };
  }

  let nextDir: 'up' | 'down' | 'hold' | null = null;
  if (next.mph != null && shown?.mph != null) {
    const diff = next.mph - shown.mph;
    nextDir = diff > 0.05 ? 'up' : diff < -0.05 ? 'down' : 'hold';
  } else if (next.mph != null) {
    nextDir = 'hold';
  }

  const nextGradeChanged = runSource !== 'gps'
    && next.incline != null
    && shown?.incline != null
    && Math.abs(next.incline - shown.incline) >= 0.5;

  const nextStage: TreadTransitionStage = !ready && running && !waitingOnHr && shownLeft <= 5
    ? 'now'
    : !ready && running && !waitingOnHr && shownLeft <= 10
      ? 'prep'
      : 'idle';

  const secLeft = Math.ceil(Math.max(0, shownLeft));
  let nextKicker: string;
  if (nextStage === 'now') {
    if (runSource === 'gps') {
      nextKicker = nextDir === 'up' ? `JOG NOW · ${secLeft}s` : nextDir === 'down' ? `WALK NOW · ${secLeft}s` : `TRANSITION · ${secLeft}s`;
    } else if (nextDir === 'up') nextKicker = `SET SPEED NOW · ${secLeft}s`;
    else if (nextDir === 'down') nextKicker = `EASE DOWN NOW · ${secLeft}s`;
    else if (nextGradeChanged) nextKicker = `SET GRADE NOW · ${secLeft}s`;
    else nextKicker = `TRANSITION · ${secLeft}s`;
  } else if (nextStage === 'prep') {
    nextKicker = `UP IN ${secLeft}s · ${fmtDur(next.seconds)}`;
  } else {
    nextKicker = `NEXT · ${fmtDur(next.seconds)}`;
  }

  const nextMphText = next.mph != null ? next.mph.toFixed(1) : '';
  const metaParts: string[] = [];
  if (next.mph != null && next.mph > 0) metaParts.push(`${fmtPace(3600 / next.mph)} /mi`);
  if (next.incline != null && runSource !== 'gps') {
    metaParts.push(nextGradeChanged ? `GRADE → ${next.incline.toFixed(1)}%` : `${next.incline.toFixed(1)}% GRADE`);
  }

  return {
    mphText,
    paceText,
    gradeText,
    gradeState,
    statusText,
    statusLevel,
    blockProgressPct,
    nextStage,
    nextKicker,
    nextLabel: next.label,
    nextColor: PHASE_COLOR[next.kind],
    nextMphText,
    nextDir,
    nextMetaText: metaParts.join(' · '),
    nextGradeChanged,
  };
}
