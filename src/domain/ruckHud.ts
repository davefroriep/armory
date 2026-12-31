import type { Sample } from '../types';
import { M_PER_MILE, fmtMiles, fmtPace, paceSecPerMile } from './gps';
import type { HrInclineStatus } from './hrIncline';
import { CORRIDOR_MPH, OVERSHOOT_MPH, type Cue, type CueLevel, type GaugeModel } from './pacer';
import type { RuckTarget } from './ruckTarget';
import { DEFAULT_HR_MAX } from '../ui/hr';

export interface PandolfArgs {
  bodyKg: number;
  packKg: number;
  spdKmh: number;
  inclinePct: number;
  terrain?: number;
}

/**
 * USARIEM Pandolf (1977) load-carriage metabolic energy expenditure in kcal/min.
 * Accurately accounts for external pack mass (`L`), body weight (`W`), speed (`v`), and grade (`g`).
 */
export function pandolfKcalPerMin(args: PandolfArgs): number {
  const { spdKmh, inclinePct, terrain = 1.0 } = args;
  if (!Number.isFinite(spdKmh) || spdKmh <= 0.2) return 0;
  const W = Number.isFinite(args.bodyKg) && args.bodyKg > 30 ? args.bodyKg : 88.5;
  const L = Number.isFinite(args.packKg) && args.packKg > 0 ? args.packKg : 0;
  const v = spdKmh / 3.6;
  const g = Number.isFinite(inclinePct) ? Math.max(0, inclinePct) : 0;
  const wattsMetabolic = 1.5 * W
    + 2.0 * (W + L) * ((L / W) ** 2)
    + terrain * (W + L) * (1.5 * v * v + 0.35 * v * g);
  return Math.max(0, wattsMetabolic * 0.01433075);
}

/** Total cumulative vertical climb in feet from treadmill incline (`inc`) or GPS altitude (`alt` with 2 m hysteresis). */
export function computeRuckVertGainFt(samples: readonly Sample[]): number {
  if (samples.length < 2) return 0;
  const hasTreadIncline = samples.some((s) => s.inc !== undefined);
  if (hasTreadIncline) {
    let elevM = 0;
    for (let i = 1; i < samples.length; i++) {
      const dd = Math.max(0, samples[i].dist - samples[i - 1].dist);
      const inc = Math.max(0, samples[i].inc ?? 0);
      if (dd > 0 && inc > 0) elevM += dd * (inc / 100);
    }
    return Math.round(elevM * 3.28084);
  }

  let elevM = 0;
  let anchorAlt: number | null = null;
  for (const s of samples) {
    if (s.alt == null || !Number.isFinite(s.alt)) continue;
    if (anchorAlt == null) {
      anchorAlt = s.alt;
      continue;
    }
    const diff = s.alt - anchorAlt;
    if (diff >= 2.0) {
      elevM += diff;
      anchorAlt = s.alt;
    } else if (diff <= -2.0) {
      anchorAlt = s.alt;
    }
  }
  return Math.round(elevM * 3.28084);
}

export interface RuckMileSplit {
  mile: number;
  paceSec: number;
  paceText: string;
  avgHr: number;
  avgInc: number | null;
}

/** Computes completed 1.0-mile splits from 1 Hz samples (`dist` in metres). */
export function computeRuckMileSplits(samples: readonly Sample[]): RuckMileSplit[] {
  if (samples.length < 2) return [];
  const splits: RuckMileSplit[] = [];
  let nextMarkM = M_PER_MILE;
  let startIdx = 0;
  let startT = samples[0].t;
  let mile = 1;

  for (let i = 1; i < samples.length; i++) {
    const cur = samples[i];
    if (cur.dist < nextMarkM) continue;
    const prev = samples[i - 1];
    const segDist = cur.dist - prev.dist;
    const frac = segDist > 0 ? Math.max(0, Math.min(1, (nextMarkM - prev.dist) / segDist)) : 1;
    const crossT = prev.t + frac * Math.max(1, cur.t - prev.t);
    const paceSec = Math.max(1, Math.round(crossT - startT));
    const slice = samples.slice(startIdx, i + 1);
    const hrs = slice.filter((x) => x.hr > 30).map((x) => x.hr);
    const incs = slice.filter((x) => x.inc !== undefined).map((x) => x.inc as number);
    splits.push({
      mile,
      paceSec,
      paceText: fmtPace(paceSec),
      avgHr: hrs.length ? Math.round(hrs.reduce((a, b) => a + b, 0) / hrs.length) : 0,
      avgInc: incs.length ? Number((incs.reduce((a, b) => a + b, 0) / incs.length).toFixed(1)) : null,
    });
    mile += 1;
    nextMarkM += M_PER_MILE;
    startIdx = i;
    startT = crossT;
  }
  return splits;
}

export interface RuckAerobicStats {
  z2HrPct: number | null;
  hrDriftPct: number | null;
}

/** Computes Zone 2 (or custom HR-band) compliance and first-vs-second half speed/HR aerobic drift once >= 10 min. */
export function computeRuckAerobicStats(
  samples: readonly Sample[],
  hrMax: number,
  hrBand?: { minBpm: number; maxBpm: number } | null,
): RuckAerobicStats {
  const validHr = samples.filter((s) => s.hr > 30);
  const maxBpm = Math.max(100, hrMax || DEFAULT_HR_MAX);
  let z2HrPct: number | null = null;
  if (validHr.length >= 10) {
    const lo = hrBand ? hrBand.minBpm : maxBpm * 0.60;
    const hi = hrBand ? hrBand.maxBpm : maxBpm * 0.75;
    const inZ2 = hrBand
      ? validHr.filter((s) => s.hr >= lo && s.hr <= hi).length
      : validHr.filter((s) => s.hr >= lo && s.hr < hi).length;
    z2HrPct = Math.round((inZ2 / validHr.length) * 100);
  }

  let hrDriftPct: number | null = null;
  if (samples.length >= 600) {
    const mid = Math.floor(samples.length / 2);
    const h1 = samples.slice(0, mid);
    const h2 = samples.slice(mid);
    const h1Hr = h1.filter((s) => s.hr > 30);
    const h2Hr = h2.filter((s) => s.hr > 30);
    if (h1Hr.length >= 30 && h2Hr.length >= 30) {
      const avgHr1 = h1Hr.reduce((a, x) => a + x.hr, 0) / h1Hr.length;
      const avgHr2 = h2Hr.reduce((a, x) => a + x.hr, 0) / h2Hr.length;
      const d1 = Math.max(0, h1[h1.length - 1].dist - h1[0].dist);
      const d2 = Math.max(0, h2[h2.length - 1].dist - h2[0].dist);
      const v1 = d1 / Math.max(1, h1.length);
      const v2 = d2 / Math.max(1, h2.length);
      if (v1 > 0.2 && v2 > 0.2 && avgHr1 > 30 && avgHr2 > 30) {
        const ef1 = v1 / avgHr1;
        const ef2 = v2 / avgHr2;
        hrDriftPct = Number((((ef1 - ef2) / ef1) * 100).toFixed(1));
      }
    }
  }

  return { z2HrPct, hrDriftPct };
}

export type RuckCoachStage = 'idle' | 'prep' | 'now' | 'final';

export interface RuckHudModel {
  bwPct: number | null;
  heroVal: string;
  heroUnit: string;
  statusText: string;
  statusLevel: CueLevel;
  pillA: string;
  pillB: string;
  pillBState: 'idle' | 'ok' | 'warn';
  clockLabel: string;
  clockText: string;
  clockHot: boolean;
  progressPct: number;
  hasGoal: boolean;
  goalPct: number | null;
  goalReached: boolean;
  etaText: string;
  coachStage: RuckCoachStage;
  coachKicker: string;
  coachTitle: string;
  coachMeta: string;
  coachRightVal: string;
  coachRightUnit: string;
  speedCue: Cue;
  gauge: GaugeModel;
  vertGainFt: number;
  vertRateFtHr: number;
}

const clampPct = (v: number, lo: number, hi: number): number =>
  Math.min(100, Math.max(0, ((v - lo) / Math.max(0.001, hi - lo)) * 100));

const OFF_GAUGE: GaugeModel = {
  off: true,
  ramp: false,
  zoneLeftPct: 0,
  zoneWidthPct: 0,
  hiZoneLeftPct: 0,
  hiZoneWidthPct: 0,
  loMarkPct: null,
  loLabel: '',
  hiMarkPct: null,
  hiLabel: '',
  needlePct: 50,
};

function mmssCeil(sec: number): string {
  const s = Math.max(0, Math.ceil(sec));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

export function computeRuckHudModel(args: {
  target: RuckTarget;
  bodyWeightKg: number;
  state: 'ready' | 'running' | 'paused' | 'summary';
  elapsedSec: number;
  mph: number;
  liveIncline: number;
  bikeFresh: boolean;
  distM: number;
  cadenceSpm: number;
  gpsStatus: string;
  gpsAccM: number | null;
  vertGainFt: number;
  z2HrPct: number | null;
  lastSplit: RuckMileSplit | null;
  effectiveIncline?: number | null;
  hrAutoStatus?: HrInclineStatus | null;
}): RuckHudModel {
  const {
    target, bodyWeightKg, state, elapsedSec, mph, liveIncline, bikeFresh,
    distM, cadenceSpm, gpsStatus, gpsAccM, vertGainFt, z2HrPct, lastSplit,
    effectiveIncline, hrAutoStatus,
  } = args;
  const effIncline = effectiveIncline !== undefined ? effectiveIncline : target.targetIncline;
  const hrAutoActive = !!(target.mode === 'indoor' && hrAutoStatus?.active);

  const isIndoor = target.mode === 'indoor';
  const running = state === 'running';
  const ready = state === 'ready';
  const paused = state === 'paused';
  const bodyLb = bodyWeightKg > 30 ? bodyWeightKg * 2.20462262 : 195;
  const bwPct = target.packLb > 0 ? Math.round((target.packLb / bodyLb) * 100) : null;

  const livePaceSec = mph >= 0.4 ? 3600 / mph : paceSecPerMile(elapsedSec, distM);
  const livePaceText = livePaceSec != null ? `${fmtPace(livePaceSec)}/mi` : '--:--/mi';
  const avgPaceSec = paceSecPerMile(elapsedSec, distM);
  const avgPaceText = avgPaceSec != null ? `${fmtPace(avgPaceSec)}/mi` : '--:--/mi';

  let heroVal = '--';
  let heroUnit = isIndoor ? 'MPH' : '/MI';
  if (isIndoor) {
    if (target.targetMph != null) {
      heroVal = target.targetMph.toFixed(1);
    } else if (bikeFresh && mph >= 0.2) {
      heroVal = mph.toFixed(1);
    } else {
      heroVal = '0.0';
    }
    heroUnit = 'MPH';
  } else if (target.targetPaceSec != null) {
    heroVal = fmtPace(target.targetPaceSec);
    heroUnit = '/MI TGT';
  } else if (avgPaceSec != null) {
    heroVal = fmtPace(avgPaceSec);
    heroUnit = '/MI AVG';
  } else {
    heroVal = fmtMiles(distM);
    heroUnit = 'MI';
  }

  let statusText = 'READY';
  let statusLevel: CueLevel = 'idle';
  let speedCue: Cue = { level: 'idle', text: '', chirp: false };
  let gauge: GaugeModel = OFF_GAUGE;

  if (isIndoor) {
    if (target.targetMph != null) {
      const lo = target.targetMph - 1.5;
      const hi = target.targetMph + 1.5;
      gauge = {
        off: false,
        ramp: false,
        zoneLeftPct: clampPct(target.targetMph - CORRIDOR_MPH, lo, hi),
        zoneWidthPct: clampPct(target.targetMph + CORRIDOR_MPH, lo, hi) - clampPct(target.targetMph - CORRIDOR_MPH, lo, hi),
        hiZoneLeftPct: 0,
        hiZoneWidthPct: 0,
        loMarkPct: null,
        loLabel: '',
        hiMarkPct: null,
        hiLabel: '',
        needlePct: clampPct(mph, lo, hi),
      };
    }

    if (ready) {
      statusText = bikeFresh && mph >= 0.4 ? `BELT ${mph.toFixed(1)}` : target.targetMph != null ? 'START SPEED' : 'FREE BELT';
      statusLevel = 'idle';
    } else if (paused) {
      statusText = 'PAUSED';
      statusLevel = 'idle';
    } else if (!bikeFresh) {
      statusText = 'NO POD';
      statusLevel = 'warn';
      speedCue = { level: 'warn', text: 'WAITING FOR SMARTTREAD POD', chirp: false };
    } else if (target.targetMph != null) {
      const diff = mph - target.targetMph;
      if (mph < 0.4) {
        statusText = 'START BELT';
        statusLevel = 'warn';
        speedCue = { level: 'warn', text: `START BELT (${target.targetMph.toFixed(1)} MPH)`, chirp: false };
      } else if (diff > OVERSHOOT_MPH) {
        statusText = `+${diff.toFixed(1)} FAST`;
        statusLevel = 'bad';
        speedCue = { level: 'bad', text: `+${diff.toFixed(1)} MPH TOO FAST — EASE OFF`, chirp: false };
      } else if (diff < -CORRIDOR_MPH) {
        statusText = `${Math.abs(diff).toFixed(1)} UNDER`;
        statusLevel = 'warn';
        speedCue = { level: 'warn', text: `${Math.abs(diff).toFixed(1)} MPH UNDER — PICK UP`, chirp: false };
      } else {
        statusText = '✓ ON PACE';
        statusLevel = 'ok';
        speedCue = { level: 'ok', text: 'PACE ON TARGET', chirp: false };
      }
    } else {
      statusText = mph >= 0.4 ? `${mph.toFixed(1)} MPH` : 'BELT IDLE';
      statusLevel = mph >= 0.4 ? 'ok' : 'idle';
    }
  } else {
    if (ready) {
      statusText = 'READY';
    } else if (paused) {
      statusText = 'PAUSED';
    } else if (gpsStatus === 'denied') {
      statusText = 'GPS DENIED';
      statusLevel = 'warn';
    } else if (gpsStatus === 'tracking' && target.targetPaceSec != null && avgPaceSec != null) {
      const diffSec = avgPaceSec - target.targetPaceSec;
      if (diffSec > 45) {
        statusText = 'PUSH PACE';
        statusLevel = 'warn';
      } else if (diffSec < -45) {
        statusText = 'FAST PACE';
        statusLevel = 'ok';
      } else {
        statusText = '✓ ON TARGET';
        statusLevel = 'ok';
      }
    } else if (gpsStatus === 'tracking' && gpsAccM != null) {
      statusText = `GPS ±${Math.round(gpsAccM)}M`;
      statusLevel = 'ok';
    } else {
      statusText = gpsStatus === 'acquiring' ? 'LOCATING…' : 'HR ONLY';
      statusLevel = gpsStatus === 'acquiring' ? 'idle' : 'warn';
    }
  }

  let pillA = '';
  let pillB = '';
  let pillBState: 'idle' | 'ok' | 'warn' = 'idle';

  if (isIndoor) {
    pillA = target.targetMph != null
      ? `${fmtPace(3600 / target.targetMph)} /mi`
      : mph >= 0.4 ? livePaceText : 'FREE PACE';
    if (effIncline != null) {
      const tgt = effIncline.toFixed(1);
      if (hrAutoActive) {
        pillB = bikeFresh && Math.abs(liveIncline - effIncline) < 0.6 ? `✓ ${tgt}% GRADE` : `${tgt}% GRADE`;
        pillBState = bikeFresh && Math.abs(liveIncline - effIncline) < 0.6 ? 'ok' : 'idle';
      } else if (bikeFresh && Math.abs(liveIncline - effIncline) >= 0.5) {
        pillB = `SET ${tgt}% GRADE`;
        pillBState = 'warn';
      } else if (bikeFresh) {
        pillB = `✓ ${tgt}% GRADE`;
        pillBState = 'ok';
      } else {
        pillB = `${tgt}% GRADE`;
      }
    } else {
      pillB = bikeFresh ? `${liveIncline.toFixed(1)}% GRADE` : 'FREE GRADE';
    }
  } else {
    pillA = target.targetPaceSec != null
      ? `LIVE ${avgPaceText}`
      : `${fmtMiles(distM)} MI`;
    pillB = gpsStatus === 'tracking' && gpsAccM != null
      ? `GPS ±${Math.round(gpsAccM)} m`
      : gpsStatus === 'denied'
        ? 'GPS OFF'
        : 'OUTDOOR GPS';
    pillBState = gpsStatus === 'tracking' ? 'ok' : gpsStatus === 'denied' ? 'warn' : 'idle';
  }

  const goalSec = target.minutes > 0 ? target.minutes * 60 : 0;
  const goalMeters = target.miles != null && target.miles > 0 ? target.miles * M_PER_MILE : 0;
  const hasGoal = goalSec > 0 || goalMeters > 0;

  let goalPct: number | null = null;
  let goalReached = false;
  if (goalMeters > 0) {
    goalPct = Math.min(100, Math.max(0, (distM / goalMeters) * 100));
    goalReached = distM >= goalMeters;
  } else if (goalSec > 0) {
    goalPct = Math.min(100, Math.max(0, (elapsedSec / goalSec) * 100));
    goalReached = elapsedSec >= goalSec;
  }

  const clockLabel = goalSec > 0
    ? (elapsedSec >= goalSec ? 'OVERTIME' : ready ? 'TARGET TIME' : 'TIME LEFT')
    : 'ELAPSED';
  const clockText = goalSec > 0
    ? (elapsedSec >= goalSec
      ? `+${mmssCeil(elapsedSec - goalSec)}`
      : mmssCeil(goalSec - elapsedSec))
    : mmssCeil(elapsedSec);
  const clockHot = running && goalSec > 0 && elapsedSec < goalSec && (goalSec - elapsedSec) <= 10;

  const progressPct = goalPct != null ? goalPct : 0;

  let etaText = '';
  if (goalMeters > 0 && !goalReached) {
    const remMeters = Math.max(0, goalMeters - distM);
    const speedMps = isIndoor && mph >= 0.4
      ? mph * 0.44704
      : elapsedSec >= 15 && distM >= 30
        ? distM / elapsedSec
        : target.targetMph != null
          ? target.targetMph * 0.44704
          : target.targetPaceSec != null
            ? M_PER_MILE / target.targetPaceSec
            : 0;
    if (speedMps > 0.2) {
      etaText = `ETA ${mmssCeil(remMeters / speedMps)}`;
    }
  }

  const vertRateFtHr = elapsedSec >= 30 && vertGainFt > 0
    ? Math.round((vertGainFt / elapsedSec) * 3600)
    : 0;

  let coachStage: RuckCoachStage = 'idle';
  if (goalReached) coachStage = 'final';
  else if (goalPct != null && goalPct >= 95) coachStage = 'now';
  else if (goalPct != null && goalPct >= 85) coachStage = 'prep';

  let coachKicker = 'RUCK COACH';
  let coachTitle = lastSplit
    ? `MILE ${lastSplit.mile} · ${lastSplit.paceText}/MI`
    : isIndoor
      ? 'SMARTTREAD LIVE'
      : 'GPS TRACKING';
  let coachRightVal = `${fmtMiles(distM)}`;
  let coachRightUnit = 'MI';

  if (goalMeters > 0) {
    const remMi = Math.max(0, target.miles! - distM / M_PER_MILE);
    coachKicker = goalReached ? 'DISTANCE GOAL REACHED' : coachStage === 'now' ? 'FINAL PUSH' : 'DISTANCE GOAL';
    coachTitle = goalReached
      ? `${target.miles!.toFixed(2)} MI COMPLETE`
      : `${remMi.toFixed(2)} MI LEFT${etaText ? ` · ${etaText}` : ''}`;
    coachRightVal = `${Math.round(goalPct ?? 0)}%`;
    coachRightUnit = 'GOAL';
  } else if (goalSec > 0) {
    coachKicker = goalReached ? 'TIME GOAL REACHED' : coachStage === 'now' ? 'FINAL SECONDS' : 'TIME GOAL';
    coachTitle = goalReached
      ? `${target.minutes} MIN COMPLETE`
      : lastSplit
        ? `MILE ${lastSplit.mile} · ${lastSplit.paceText}/MI`
        : `${fmtMiles(distM)} MI COVERED`;
    coachRightVal = `${Math.round(goalPct ?? 0)}%`;
    coachRightUnit = 'GOAL';
  } else if (vertGainFt > 0) {
    coachRightVal = `+${vertGainFt}`;
    coachRightUnit = 'FT VERT';
  }

  const hrAlertMeta = hrAutoActive && hrAutoStatus && (
    hrAutoStatus.state === 'manual_override'
    || hrAutoStatus.state === 'no_hr'
    || hrAutoStatus.state === 'at_max'
    || hrAutoStatus.state === 'at_min'
  )
    ? hrAutoStatus.detailText
    : '';
  const metaParts = hrAlertMeta
    ? [hrAlertMeta]
    : [
        vertGainFt > 0 ? `+${vertGainFt} ft climb` : '',
        vertRateFtHr > 0 ? `${vertRateFtHr} ft/hr` : '',
        cadenceSpm > 0 ? `${Math.round(cadenceSpm)} spm` : '',
        z2HrPct != null ? `${hrAutoActive ? 'In-band' : 'Z2'} ${z2HrPct}%` : '',
        !vertGainFt && !cadenceSpm && z2HrPct == null
          ? (bwPct != null ? `${target.packLb} lb (${bwPct}% BW)` : 'Bodyweight walk')
          : '',
      ].filter(Boolean);

  return {
    bwPct,
    heroVal,
    heroUnit,
    statusText,
    statusLevel,
    pillA,
    pillB,
    pillBState,
    clockLabel,
    clockText,
    clockHot,
    progressPct,
    hasGoal,
    goalPct,
    goalReached,
    etaText,
    coachStage,
    coachKicker,
    coachTitle,
    coachMeta: metaParts.join(' · '),
    coachRightVal,
    coachRightUnit,
    speedCue,
    gauge,
    vertGainFt,
    vertRateFtHr,
  };
}
