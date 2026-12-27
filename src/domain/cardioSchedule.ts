import { PHASE_COLOR, fmtRpm, targetWatts, type PhaseKind, type Program, type Segment } from './programs';

export interface NativeCardioSegment {
  index: number;
  kind: PhaseKind;
  label: string;
  tag: string;
  targetText: string;
  startMs: number;
  endMs: number;
  watts: number;
  rpm: number;
  mph: number;
  incline: number;
  allOut: boolean;
  openGate: boolean;
  color: number;
}

export interface NativeCardioSchedule {
  title: string;
  equipment: 'airbike' | 'spin' | 'treadmill';
  spinDeviceId: string;
  treadTargetUrl: string;
  elapsedMs: number;
  sound: boolean;
  volume: number;
  warnSec: number;
  segments: NativeCardioSegment[];
}

export function hexColorToArgb(hex: string): number {
  const clean = hex.trim().replace(/^#/, '');
  if (!/^[0-9a-fA-F]{6}$/.test(clean)) return 0xff1e9bff;
  return (0xff000000 | parseInt(clean, 16)) >>> 0;
}

export function conciseSegTarget(g: Segment): string {
  if (g.mph != null) return `${g.mph.toFixed(1)} mph`;
  if (g.watts != null) return `${Math.round(g.watts)} W`;
  if (g.rpm == null) return 'Rest';
  if (g.allOut) return `${fmtRpm(g.rpm)}+ RPM`;
  const w = targetWatts(g);
  return w != null ? `${fmtRpm(g.rpm)} RPM · ${w} W` : `${fmtRpm(g.rpm)} RPM`;
}

export function buildNativeCardioSchedule(args: {
  title: string;
  program: Program;
  segments: Segment[];
  elapsedSec: number;
  goalMinutes?: number;
  equipment: 'airbike' | 'spin' | 'treadmill';
  spinDeviceId: string | null;
  treadTargetUrl?: string | null;
  sound: boolean;
  volume: number;
  warnSec?: number;
  openGateIndex?: number;
}): NativeCardioSchedule | null {
  const {
    title,
    program,
    segments,
    elapsedSec,
    goalMinutes = 0,
    equipment,
    spinDeviceId,
    treadTargetUrl = null,
    sound,
    volume,
    warnSec = 5,
    openGateIndex = -1,
  } = args;

  const outSegs: NativeCardioSegment[] = [];
  if (segments.length > 0) {
    let cursorMs = 0;
    for (let i = 0; i < segments.length; i++) {
      const g = segments[i];
      const durMs = Math.max(1000, Math.round(g.seconds * 1000));
      const startMs = cursorMs;
      const endMs = startMs + durMs;
      cursorMs = endMs;
      outSegs.push({
        index: i,
        kind: g.kind,
        label: g.label,
        tag: g.tag ?? '',
        targetText: conciseSegTarget(g),
        startMs,
        endMs,
        watts: g.watts != null ? Math.round(g.watts) : -1,
        rpm: g.rpm != null ? g.rpm : -1,
        mph: g.mph != null ? g.mph : -1,
        incline: g.incline != null ? g.incline : -1,
        allOut: !!g.allOut,
        openGate: i === openGateIndex,
        color: hexColorToArgb(PHASE_COLOR[g.kind]),
      });
    }
  } else if (program.goal?.type === 'time' && goalMinutes > 0) {
    const durMs = Math.max(60_000, Math.round(goalMinutes * 60_000));
    outSegs.push({
      index: 0,
      kind: 'steady',
      label: 'GOAL',
      tag: '',
      targetText: `${Math.round(goalMinutes)} min`,
      startMs: 0,
      endMs: durMs,
      watts: -1,
      rpm: -1,
      mph: -1,
      incline: -1,
      allOut: false,
      openGate: false,
      color: hexColorToArgb(PHASE_COLOR.steady),
    });
  } else {
    return null;
  }

  return {
    title,
    equipment,
    spinDeviceId: spinDeviceId ?? '',
    treadTargetUrl: (treadTargetUrl ?? '').trim().replace(/\/+$/, ''),
    elapsedMs: Math.max(0, Math.round(elapsedSec * 1000)),
    sound,
    volume: Math.max(0, Math.min(1, volume)),
    warnSec: Math.max(0, Math.round(warnSec)),
    segments: outSegs,
  };
}

export function shouldSuppressLateJsChime(args: {
  isNative: boolean;
  hidden: boolean;
  nativeScheduleActive: boolean;
  locIndex: number;
  locIntoSec: number;
  nativeHandledIndex: number;
}): boolean {
  const { isNative, hidden, nativeScheduleActive, locIndex, locIntoSec, nativeHandledIndex } = args;
  if (!isNative || !nativeScheduleActive) return false;
  return hidden || nativeHandledIndex >= locIndex || locIntoSec > 3.0;
}
