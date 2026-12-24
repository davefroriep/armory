import { isRampUpTransition } from './pacer';
import type { Segment } from './programs';

export type BeaconStage = 'idle' | 'cruise' | 'countdown' | 'flash';
export type BeaconTone = 'up' | 'down' | 'run' | 'rest' | 'neutral';

export interface TransitionBeaconInput {
  running: boolean;
  ready: boolean;
  paused: boolean;
  shown: Segment | null;
  next: Segment | null;
  /** Seconds remaining in the active timed block (use Infinity or >9000 for open-ended blocks). */
  remainingSec: number;
  /** True while waiting on an HR recovery gate (suppresses false 5s countdown). */
  waitingOnHr: boolean;
  /** Seconds elapsed since the most recent mid-workout block transition (null if none yet). */
  transitionAgeSec: number | null;
}

export interface TransitionBeaconState {
  stage: BeaconStage;
  tone: BeaconTone;
  /** Number of lit LEDs per side (0..5), collapsing inward toward the center on 5..1 countdown. */
  litPerSide: number;
  /** True during the final 2 seconds of countdown for faster pulse cadence. */
  urgent: boolean;
  /** Countdown integer (5..1) when in countdown stage, otherwise null. */
  secLeft: number | null;
}

export const BEACON_WARN_SEC = 5;
export const BEACON_FLASH_SEC = 4;

function cruiseTone(seg: Segment | null): BeaconTone {
  if (!seg) return 'neutral';
  if (seg.kind === 'work') return 'run';
  if (seg.kind === 'rest' || seg.kind === 'float' || seg.kind === 'cooldown') return 'rest';
  return 'neutral';
}

function transitionTone(from: Segment | null, to: Segment | null): BeaconTone {
  if (!to) return 'neutral';
  if (isRampUpTransition(from, to) || to.kind === 'work') return 'up';
  if (to.kind === 'rest' || to.kind === 'float' || to.kind === 'cooldown') return 'down';
  return 'up';
}

function landedTone(seg: Segment | null): BeaconTone {
  if (!seg) return 'neutral';
  if (seg.kind === 'work') return 'up';
  if (seg.kind === 'rest' || seg.kind === 'float' || seg.kind === 'cooldown') return 'down';
  return 'neutral';
}

/**
 * Computes the visual state of the top 5+5 collapsing transition light bar and full-screen
 * peripheral flash overlay across all timed cardio modalities (Treadmill, AirBike, Spin).
 */
export function computeTransitionBeacon(input: TransitionBeaconInput): TransitionBeaconState {
  const { running, ready, paused, shown, next, remainingSec, waitingOnHr, transitionAgeSec } = input;
  if (!running || ready || paused) {
    return { stage: 'idle', tone: cruiseTone(shown), litPerSide: 5, urgent: false, secLeft: null };
  }

  // Countdown takes priority whenever a timed transition is <= 5s away
  const hasTimedNext = next !== null && !waitingOnHr && Number.isFinite(remainingSec) && remainingSec > 0 && remainingSec <= BEACON_WARN_SEC;
  if (hasTimedNext) {
    const secLeft = Math.max(1, Math.min(5, Math.ceil(remainingSec)));
    return {
      stage: 'countdown',
      tone: transitionTone(shown, next),
      litPerSide: secLeft,
      urgent: remainingSec <= 2,
      secLeft,
    };
  }

  // Post-transition full-screen flash burst for 4s after entering a new block
  if (transitionAgeSec != null && Number.isFinite(transitionAgeSec) && transitionAgeSec >= 0 && transitionAgeSec < BEACON_FLASH_SEC) {
    return {
      stage: 'flash',
      tone: landedTone(shown),
      litPerSide: 5,
      urgent: true,
      secLeft: null,
    };
  }

  // Calm dark-room cruise state (subtle dim top bar, zero screen wash)
  return {
    stage: 'cruise',
    tone: cruiseTone(shown),
    litPerSide: 5,
    urgent: false,
    secLeft: null,
  };
}
