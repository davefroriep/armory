import type { Segment } from './domain/programs';
import type { FreestyleTreadState } from './domain/treadmillCockpit';

export type Equipment = 'strength' | 'treadmill' | 'spin' | 'airbike';

export type RunSourceMode = 'smart' | 'manual' | 'gps';

export const EQUIPMENT_LABEL: Record<Equipment, string> = {
  strength: 'Strength',
  treadmill: 'Run',
  spin: 'Spin Bike',
  airbike: 'AirBike',
};

/** One recorded second of a workout. */
export interface Sample {
  /** Active seconds since workout start. */
  t: number;
  w: number;
  cad: number;
  hr: number;
  /** Cumulative session metres. */
  dist: number;
  /** Cumulative session Assault calories. */
  kcal: number;
  /** Target RPM for this second (0 = none). */
  tr: number;
  /** Treadmill speed in km/h (optional). */
  spd?: number;
  /** Treadmill incline in % grade (optional). */
  inc?: number;
  /** GPS position for outdoor ruck (WGS84 degrees / metres). */
  lat?: number;
  lon?: number;
  alt?: number;
}

export type UploadState = 'none' | 'pending' | 'done';

export interface WorkoutMeta {
  id: string;
  equipment: Equipment;
  programId: string;
  name: string;
  startEpochMs: number;
  /** 'active' until Finish; recovered on next launch if the app died mid-workout. */
  status: 'active' | 'finished' | 'saved' | 'discarded';
  seconds: number;
  kj: number;
  avgW: number;
  maxW: number;
  avgHr: number;
  maxHr: number;
  rpe: number | null;
  eventId: number | null;
  /** Out-of-order / cherry-picked rolling plan slot (`"${stepIndex}:${slotIndex}"`). */
  planSlot?: string | null;
  upload: UploadState;
  /** True once the Intervals activity has its RPE / type patched. */
  patched: boolean;
  activityId: string | null;
  lastError: string | null;
  /** Per-rep / recovery progress line appended to the Intervals.icu description. */
  notes?: string;
  /** Released/skipped cardio segment durations (segment index -> real length in seconds) for crash resume. */
  releasedGates?: Record<number, number>;
  /** GPS distance in metres for outdoor ruck / run. */
  distanceM?: number;
  /** True when recorded outdoors via GPS (instead of indoor treadmill belt). */
  outdoor?: boolean;
  /** Run source mode used during a treadmill/run session for exact crash recovery. */
  runSource?: RunSourceMode;
  /** Live-adjusted treadmill segment timeline for exact crash recovery. */
  customSegments?: Segment[];
  /** Active Freestyle treadmill Run/Rest state for exact crash recovery. */
  freestyleState?: FreestyleTreadState;
  /** Active HR Auto-Incline state for exact crash recovery across Indoor Ruck & Smart Treadmill. */
  hrAutoMeta?: {
    enabled: boolean;
    minBpm: number;
    maxBpm: number;
    minInclinePct: number;
    maxInclinePct: number;
    liveInclinePct: number;
    nudges: number;
  };
}
