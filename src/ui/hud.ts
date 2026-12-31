import { bikeFrame, bikeFresh, hrBeat, hrFresh, live, mergeNativeHr, pushTreadmill, resetTreadmillOdometer, treadmillBleFresh } from '../ble/telemetry';
import { spinLink } from '../ble/devices';
import { bikeStatusNote, ensureSensors, setRunGpsStatus } from '../ble/sources';
import { createTreadmillLanFailover, type TreadmillLanFailover } from '../ble/treadmillLan';
import { shouldPreRampTreadmill } from '../ble/treadmillControl';
import { TreadmillDeckSession } from '../ble/treadmillSession';
import { audio, buzz } from '../audio/audio';
import { computeTransitionBeacon } from '../domain/beacon';
import { buildNativeCardioSchedule, shouldSuppressLateJsChime } from '../domain/cardioSchedule';
import { WorkoutEngine } from '../domain/engine';
import {
  CORRIDOR_MPH, CORRIDOR_RPM, CORRIDOR_WATTS, RAMP_TRANSITION_SEC, computeGaugeModel, computeTreadHudModel, cueFor, hrCue,
  isRampUpTransition, pacerDecision, rampCueFor, rampSpeedCueFor, rampWattsCueFor, speedCueFor,
  spinErgAction, wattsCueFor, type Cue, type PacerConfig, type TreadHudModel,
} from '../domain/pacer';
import { fmtPace, paceSecPerMile } from '../domain/gps';
import { computeRuckAerobicStats, computeRuckVertGainFt } from '../domain/ruckHud';
import {
  HrInclineController, defaultHrInclineEnabledForProgram, formatHrAutoSummaryNote,
  isHrInclineEligibleProgram, type HrInclinePrefs, type HrInclineStatus,
} from '../domain/hrIncline';
import { recoveryLimitBpm, type RecoveryMode } from '../domain/gate';
import { repNote, repStats, type RepStat } from '../domain/reps';
import {
  PHASE_COLOR, adjustProgramReps, applyProgramPhaseOverrides, applyProgramTarget, canAdjustProgramReps,
  clampProgramTarget, countWorkReps, effectiveProgramTarget, evaluateCardioProgression,
  extractProgramPhaseOverrides, fmtDur, fmtMiles, fmtRpm, formatHudRepLabel, formatHudTrimLabel,
  formatProgramOverview, plannedDistanceMiles, programById, remainingDistanceMiles, repBounds, targetWatts, totalSeconds,
  type Program, type ProgramPhaseOverrides, type Segment,
} from '../domain/programs';
import {
  estimateAirbikeZ5Targets, extractAirbikeZ5Observation, isAirbikeZ5Program, type Z5Observation,
} from '../domain/z5Estimator';
import {
  GALLOWAY_RATIOS, TREAD_INCLINE_STEP, TREAD_PLANNED_TIME_MIN, TREAD_REST_TIME_MIN, TREAD_SPEED_STEP, TREAD_TIME_STEP,
  adjustFreestyleIncline, adjustFreestyleRestTime, adjustFreestyleSpeed,
  adjustPlannedTreadDuration, adjustPlannedTreadIncline, adjustPlannedTreadSpeed,
  checkFreestyleTick, computePauseModalPlan, createFreestyleState, detectGallowayRatio, freestyleActiveIncline, freestyleActiveMph,
  freestyleCurrentSegment, freestyleOppositeSegment, freestylePrefsFromState, freestyleToSegments,
  isGallowayProgram, resolveFreestyleManualPace, restartPlannedActiveBlock, switchGallowayRatio, toggleFreestyleMode, toggleFreestyleRestOpenEnded,
  type FreestyleTreadState, type GallowayRatio, type PauseModalPlan,
} from '../domain/treadmillCockpit';
import { FTP_LINE_H, profileBar } from '../domain/profile';
import { WindowAvg } from '../domain/smooth';
import { calendar } from '../intervals/calendar';
import * as nativeService from '../native/service';
import {
  getNativeTelemetry, isNative, onNativeCardioSync, workoutService,
} from '../native/service';
import { getSettings, settingsChanged, updateSettings } from '../store/settings';
import { allMeta, getMeta, getSamples, putMeta } from '../store/db';
import type { RunSourceMode } from '../types';
import { discard } from '../workout/sync';
import { GpsTracker } from '../workout/gps';
import { workoutKeepAlive } from '../workout/keepAlive';
import { Recorder } from '../workout/recorder';
import { allowNextRoute } from '../main';
import { ICON, esc, hms, mmss } from './dom';
import { topbar, wireChips } from './chrome';
import { ZONE_COLOR, hrZone } from './hr';
import { openHrAutoSheet, paintHrAutoBar } from './hrAutoSheet';
import { toast } from './lifts/kit';
import { WorkoutPauseController } from './pauseModal';
import { renderSummary } from './summaryView';
import { consumePendingPhaseOverrides, openProgramTargetsSheet } from './targetSheet';
import { LeaveGuard } from './leaveGuard';
import { buildCardioHrTrace, buildCardioHrZones, buildCardioRepSplits, buildCardioZ2Stats } from '../wallboard/cardioMetrics';
import type {
  WallboardCardioProfileSeg, WallboardCardioRepSplit, WallboardCardioZ2Stats,
} from '../wallboard/snapshot';
import { setWallboardCardioState } from '../wallboard/state';

/** Display smoothing for cadence and power. The gauge needle + cue use their own window (Settings). */
const SMOOTH_MS = 3000;
const rpmTxt = (g: Segment): string => `${fmtRpm(g.rpm ?? 0)}${g.allOut ? '+' : ''}`;
const appForeground = (): boolean => {
  try {
    if (typeof nativeService.isAppForeground === 'function') return nativeService.isAppForeground();
  } catch {
    // Partial test mocks of native/service may omit isAppForeground.
  }
  return typeof document === 'undefined' || !document.hidden;
};

export { computeTreadHudModel, type TreadHudModel };

export function hudScreen(root: HTMLElement, args: string[], query: URLSearchParams): () => void {
  const program = programById(args[0]);
  if (!program) {
    location.hash = '#/airbike';
    return () => {};
  }
  return new Hud(root, program, query.get('pick'), query.get('resume'), query.get('guest') === '1', query.get('target')).mount();
}

class Hud {
  private baseProgram: Program;
  private eq: 'airbike' | 'spin' | 'treadmill';
  private p: Program;
  private readonly guest: boolean;
  private storedTarget: number | null;
  private initialTarget: number | null;
  private sessionTarget: number | null;
  private readonly defaultReps: number;
  private manualLvl = 10;
  private lastErgMode: number | null = null;
  private lastErgWatts: number | null = null;
  private lastErgAt = 0;
  private ergAcked = false;
  private engine: WorkoutEngine;
  private rec: Recorder | null = null;
  private goal: number;
  private timer: ReturnType<typeof setInterval> | null = null;
  private offFrame: (() => void) | null = null;
  private offRec: (() => void) | null = null;
  private offSmooth: (() => void) | null = null;
  private offBgDrive: (() => void) | null = null;
  private offChips: (() => void) | null = null;
  private offCardioSync: (() => void) | null = null;
  private offSpinLink: (() => void) | null = null;
  private offSettings: (() => void) | null = null;
  private treadLan: TreadmillLanFailover | null = null;
  private treadDeck: TreadmillDeckSession | null = null;
  private hrAuto: HrInclineController | null = null;
  private lastHrStatus: HrInclineStatus | null = null;
  private hrUsedInSession = false;
  private speedDetachedByOverride = false;
  private closeHrSheet: (() => void) | null = null;
  private pauseCtl: WorkoutPauseController | null = null;
  private preRampedIndex = -1;
  private freePreRampedBlockStart = -1;
  private gps: GpsTracker | null = null;
  private lastRunSource: RunSourceMode = 'smart';
  private lastManualPushSec = -1;
  private isFreeTread: boolean;
  private freestyle: FreestyleTreadState;
  private freeWarnedBlockStart = -1;
  private freeTlSig = '';
  private freeTlSec = -1;
  private holdCleanups: (() => void)[] = [];
  private closeTargetsSheet: (() => void) | null = null;
  private lastBgDriveAt = 0;
  private lastIndex = -2;
  private lastBeaconTransitionAt: number | null = null;
  private pausePlan: PauseModalPlan | null = null;
  private beaconCells: HTMLElement[] = [];
  private ratioBtns: HTMLButtonElement[] = [];
  private nativeHandledIndex = -1;
  private nativeHandledComplete = false;
  private nativeScheduleActive = false;
  private lastSyncedSpinId = '';
  private lockSince: number | null = null;
  private lastChirp = 0;
  private lastSvc = 0;
  private completeShown = false;
  private finishing = false;
  private drainingNativePromise: Promise<void> | null = null;
  private dead = false;
  private view: 'hud' | 'summary' = 'hud';
  private cadAvg = new WindowAvg(SMOOTH_MS);
  private wAvg = new WindowAvg(SMOOTH_MS);
  private spdAvg = new WindowAvg(SMOOTH_MS);
  private tlIndex = -2;
  private tlReady = true;
  private tlSegEls: HTMLElement[] = [];
  private tlGeom: { trackW: number; segs: { left: number; width: number }[] } | null = null;
  private vertCacheRecId = '';
  private vertCacheLen = 0;
  private vertCacheHasInc = false;
  private vertCacheElevM = 0;
  private vertCacheAnchorAlt: number | null = null;
  private vertCacheFt = 0;
  private lastWbPushAt = 0;
  private lastWbSig = '';
  private wbActive = false;
  private wbProfileSegs: WallboardCardioProfileSeg[] = [];
  private wbMetricsKey = '';
  private wbMetricsCache: {
    hrZones: [number, number, number, number, number];
    hrTrace: { pts: [number, number][]; min: number; max: number } | null;
    repSplits?: WallboardCardioRepSplit[];
    z2Stats?: WallboardCardioZ2Stats;
  } | null = null;
  private guard = new LeaveGuard(() => this.active);
  /** Live state of the gated recovery block (null outside gated blocks). */
  private gateState: { waiting: boolean; timerOnly: boolean; into: number; minSec: number; nominal: number; hrLimit: number } | null = null;
  private el!: Record<string, HTMLElement>;

  constructor(
    private root: HTMLElement,
    baseProgram: Program,
    private planSlot: string | null = null,
    private resumeId: string | null = null,
    guest = false,
    targetParam: string | null = null,
  ) {
    const st = getSettings();
    this.baseProgram = baseProgram;
    this.eq = baseProgram.equipment ?? 'airbike';
    this.isFreeTread = this.eq === 'treadmill' && baseProgram.segments.length === 0;
    this.freestyle = createFreestyleState(st.freestyleTread);
    this.guest = guest;
    this.storedTarget = effectiveProgramTarget(baseProgram, st.programTargets);
    const parsedParam = targetParam != null ? Number(targetParam) : NaN;
    const overrideTarget = Number.isFinite(parsedParam) && parsedParam > 0
      ? clampProgramTarget(baseProgram, parsedParam)
      : null;
    this.initialTarget = this.guest && overrideTarget != null ? overrideTarget : this.storedTarget;
    this.sessionTarget = overrideTarget ?? this.initialTarget;
    const pendingPhaseOv = this.guest ? null : consumePendingPhaseOverrides(baseProgram.id);
    const savedPhaseOv = this.guest ? null : (st.programPhaseOverrides?.[baseProgram.id] ?? null);
    this.p = applyProgramPhaseOverrides(baseProgram, this.sessionTarget, pendingPhaseOv ?? savedPhaseOv);
    this.defaultReps = countWorkReps(baseProgram);
    this.engine = new WorkoutEngine(this.p);
    this.engine.setRecoveryMode(this.guest ? 'timed' : st.recoveryMode);
    this.goal = this.p.goal?.def ?? 0;
    if (this.eq === 'treadmill' && isHrInclineEligibleProgram(this.baseProgram)) {
      const prefs = st.hrInclinePrefs;
      const defaultOn = !this.guest && defaultHrInclineEnabledForProgram(this.baseProgram);
      let initInc = this.isFreeTread
        ? this.freestyle.runIncline
        : (this.p.segments.find((g) => g.kind === 'steady')?.incline ?? this.p.segments[0]?.incline ?? 0);
      if (defaultOn && !this.isFreeTread) {
        const clamped = Math.max(prefs.minInclinePct, Math.min(prefs.maxInclinePct, initInc));
        if (clamped !== initInc) {
          initInc = clamped;
          const idx = this.p.segments.findIndex((g) => g.kind === 'steady');
          if (idx >= 0) {
            this.p = {
              ...this.p,
              segments: this.p.segments.map((g, i) => (i === idx ? { ...g, incline: clamped } : g)),
            };
            this.engine.setProgram(this.p);
          }
        }
      }
      this.hrAuto = new HrInclineController({
        enabled: defaultOn,
        minBpm: prefs.minBpm,
        maxBpm: prefs.maxBpm,
        minInclinePct: prefs.minInclinePct,
        maxInclinePct: prefs.maxInclinePct,
        athleteHrMax: st.hrMax,
      }, initInc);
      this.lastHrStatus = this.hrAuto.status;
    }
  }

  // ------------------------------------------------------------------ mount / teardown

  private runSource(): RunSourceMode {
    return this.eq === 'treadmill' ? getSettings().runSource : 'smart';
  }

  private get isGpsRun(): boolean {
    return this.eq === 'treadmill' && this.runSource() === 'gps';
  }

  private isAutoTreadActive(): boolean {
    return this.treadDeck?.isAutoActive() === true;
  }

  private isHrAutoEligible(): boolean {
    return this.eq === 'treadmill' && this.runSource() === 'smart' && !!this.hrAuto;
  }

  private syncHrAutoMeta(): void {
    if (!this.rec || this.guest || !this.hrAuto || !this.isHrAutoEligible()) return;
    const cfg = this.hrAuto.config;
    this.rec.meta.hrAutoMeta = {
      enabled: cfg.enabled,
      minBpm: cfg.minBpm,
      maxBpm: cfg.maxBpm,
      minInclinePct: cfg.minInclinePct,
      maxInclinePct: cfg.maxInclinePct,
      liveInclinePct: this.hrAuto.status.commandedInclinePct,
      nudges: this.hrAuto.status.nudgeCount,
    };
    void putMeta(this.rec.meta);
  }

  private applyHudLiveIncline(nextInc: number, now: number): void {
    if (this.isFreeTread) {
      this.freestyle = { ...this.freestyle, runIncline: nextInc };
      if (this.rec && !this.guest) {
        this.rec.meta.freestyleState = this.freestyle;
        void putMeta(this.rec.meta);
      }
      this.refreshFreestyleTimeline(true, this.active ? this.engine.elapsed(now) : 0);
    } else if (this.p.segments.length) {
      const idx = this.engine.state === 'ready'
        ? this.p.segments.findIndex((g) => g.kind === 'steady')
        : Math.max(0, this.engine.locate(now).index);
      if (idx >= 0 && this.p.segments[idx]?.kind === 'steady') {
        const nextSegs = this.p.segments.map((g, i) => (i === idx ? { ...g, incline: nextInc } : g));
        this.p = { ...this.p, segments: nextSegs };
        this.engine.setProgram(this.p);
        if (this.rec && !this.guest) {
          this.rec.meta.customSegments = this.p.segments;
          void putMeta(this.rec.meta);
        }
        this.refreshProfileBars();
      }
    }
    this.syncHrAutoMeta();
    if (this.engine.state === 'running') this.syncNativeCardio(false, now);
  }

  private openHudHrSheet(): void {
    if (!this.isHrAutoEligible() || !this.hrAuto) return;
    const ctrl = this.hrAuto;
    const cfg = ctrl.config;
    this.closeHrSheet?.();
    this.closeHrSheet = openHrAutoSheet({
      enabled: cfg.enabled,
      autoTreadEnabled: getSettings().autoTreadEnabled,
      prefs: {
        minBpm: cfg.minBpm,
        maxBpm: cfg.maxBpm,
        minInclinePct: cfg.minInclinePct,
        maxInclinePct: cfg.maxInclinePct,
      },
      getLiveStatus: () => (this.active && this.lastHrStatus
        ? {
            status: this.lastHrStatus,
            liveHr: hrFresh() ? live.hr : 0,
            hrFresh: hrFresh(),
            liveIncline: bikeFresh() ? live.incline : 0,
            bikeFresh: bikeFresh(),
            running: this.engine.state === 'running',
            autoTreadEnabled: getSettings().autoTreadEnabled,
            upperOnline: this.treadDeck?.online === true,
          }
        : null),
      onChange: ({ enabled: nextOn, prefs: nextPrefs }: { enabled: boolean; prefs: HrInclinePrefs }) => {
        const now = Date.now();
        if (!this.guest) updateSettings({ hrInclinePrefs: { ...nextPrefs } });
        ctrl.updateConfig({
          enabled: nextOn,
          minBpm: nextPrefs.minBpm,
          maxBpm: nextPrefs.maxBpm,
          minInclinePct: nextPrefs.minInclinePct,
          maxInclinePct: nextPrefs.maxInclinePct,
          athleteHrMax: getSettings().hrMax,
        }, now);
        if (nextOn) {
          if (this.active) this.hrUsedInSession = true;
          if (ctrl.status.state !== 'manual_override') {
            const targetSeg = this.engine.state === 'ready' && !this.isFreeTread
              ? (this.p.segments.find((g) => g.kind === 'steady') ?? null)
              : this.currentTreadSegment(now);
            const phaseOk = this.isFreeTread
              ? this.freestyle.mode === 'run'
              : targetSeg?.kind === 'steady';
            if (phaseOk && targetSeg?.incline != null) {
              const clamped = Math.max(nextPrefs.minInclinePct, Math.min(nextPrefs.maxInclinePct, targetSeg.incline));
              if (clamped !== targetSeg.incline) {
                this.applyHudLiveIncline(clamped, now);
                ctrl.notifyCommandedIncline(clamped, bikeFresh() ? live.incline : 0, now, {
                  trackUsage: this.active,
                  resetUsageIfIdle: !this.active,
                });
                if (this.engine.state === 'running' && this.treadDeck) {
                  const beltMoving = this.runSource() === 'smart' && bikeFresh() && (live.spd / 1.609344) >= 0.45;
                  void this.treadDeck.applyTarget(null, clamped, {
                    immediate: false,
                    force: true,
                    running: true,
                    beltMoving,
                  });
                }
              }
            }
          }
        }
        this.lastHrStatus = ctrl.status;
        this.syncHrAutoMeta();
        this.loop();
      },
      onResumeOverride: () => {
        const now = Date.now();
        const phys = bikeFresh() ? live.incline : ctrl.commandedIncline;
        const snapped = ctrl.resumeFromOverride(phys, now);
        this.speedDetachedByOverride = true;
        this.lastHrStatus = ctrl.status;
        this.applyHudLiveIncline(snapped, now);
        const phaseOk = this.isFreeTread
          ? this.freestyle.mode === 'run'
          : this.currentTreadSegment(now)?.kind === 'steady';
        if (this.engine.state === 'running' && phaseOk && this.treadDeck) {
          const beltMoving = this.runSource() === 'smart' && bikeFresh() && (live.spd / 1.609344) >= 0.45;
          this.treadDeck.resetDedupe();
          void this.treadDeck.applyTarget(null, snapped, {
            immediate: true,
            force: true,
            running: true,
            beltMoving,
          });
        }
        toast(`HR Auto resumed at ${snapped.toFixed(1)}%`);
        this.loop();
      },
    });
  }

  private currentTreadSegment(now = Date.now()): Segment | null {
    if (this.eq !== 'treadmill') return null;
    if (this.isFreeTread) {
      return freestyleCurrentSegment(this.freestyle, this.active ? this.engine.elapsed(now) : 0, !this.active);
    }
    if (this.engine.state === 'ready') return this.p.segments[0] ?? null;
    return this.engine.locate(now).seg;
  }

  private pushAutoTreadTarget(seg: Segment | null, opts: { immediate?: boolean; force?: boolean } = {}): void {
    if (!this.treadDeck || !seg || seg.mph == null) return;
    this.speedDetachedByOverride = false;
    const beltMoving = this.runSource() === 'smart' && bikeFresh() && (live.spd / 1.609344) >= 0.45;
    const isHrPhase = this.isFreeTread ? this.freestyle.mode === 'run' : seg.kind === 'steady';
    void this.treadDeck.applyTarget(seg.mph, seg.incline ?? null, {
      ...opts,
      running: this.engine.state === 'running',
      beltMoving,
    }).then((ok) => {
      if (ok && !this.dead && seg.incline != null && this.hrAuto && this.isHrAutoEligible()) {
        this.hrAuto.notifyCommandedIncline(seg.incline, bikeFresh() ? live.incline : 0, Date.now(), {
          trackUsage: isHrPhase,
          resetUsageIfIdle: isHrPhase,
        });
      }
    });
  }

  private releaseAutoTread(): void {
    void this.treadDeck?.releaseOnPauseOrFinish();
  }

  private probeUpperMaster(force = false): void {
    if (!this.treadDeck) return;
    void this.treadDeck.probe(force, 1200).then(() => {
      if (!this.dead) this.paintAutoTreadPill();
    });
  }

  private paintAutoTreadPill(): void {
    this.treadDeck?.paintPill(this.el?.tnAuto);
  }

  private toggleAutoTread(): void {
    if (!this.treadDeck) return;
    const seg = this.currentTreadSegment();
    const beltMoving = this.runSource() === 'smart' && bikeFresh() && (live.spd / 1.609344) >= 0.45;
    const nowOn = this.treadDeck.toggleAuto(() => {
      return seg ? { mph: seg.mph, incline: seg.incline ?? null, beltMoving } : null;
    }, this.engine.state === 'running');
    if (nowOn && this.engine.state === 'running') {
      this.speedDetachedByOverride = false;
      if (seg?.incline != null && this.hrAuto && this.isHrAutoEligible()) {
        const isHrPhase = this.isFreeTread ? this.freestyle.mode === 'run' : seg.kind === 'steady';
        this.hrAuto.notifyCommandedIncline(seg.incline, bikeFresh() ? live.incline : 0, Date.now(), {
          trackUsage: isHrPhase,
          resetUsageIfIdle: isHrPhase,
        });
        this.lastHrStatus = this.hrAuto.status;
      }
    }
    if (this.engine.state === 'running') this.syncNativeCardio(false);
    this.paintAutoTreadPill();
  }

  private resolveManualPace(tSec: number): { spdKmh: number; inclinePct: number; weightKg: number } {
    const wt = getSettings().weightKg ?? 88.5;
    if (this.isFreeTread) {
      const fp = resolveFreestyleManualPace(this.freestyle, tSec);
      return { spdKmh: fp.mph * 1.609344, inclinePct: fp.incline, weightKg: wt };
    }
    if (!this.p.segments.length) {
      return { spdKmh: 0, inclinePct: 0, weightKg: wt };
    }
    const segs = this.engine.segments(Math.max(tSec, this.engine.elapsed(Date.now())));
    let acc = 0;
    let targetSeg: Segment | null = segs[segs.length - 1] ?? null;
    for (const seg of segs) {
      acc += Math.max(0, seg.seconds);
      if (tSec < acc) { targetSeg = seg; break; }
    }
    const mph = targetSeg?.mph ?? 0;
    const inc = targetSeg?.incline ?? 0;
    return { spdKmh: mph * 1.609344, inclinePct: inc, weightKg: wt };
  }

  private syncTreadmillSourceMode(): void {
    if (this.eq !== 'treadmill') return;
    const src = this.runSource();
    if (src === 'smart') {
      void this.gps?.stop();
      this.gps = null;
      setRunGpsStatus('idle');
      if (!this.treadLan) this.treadLan = createTreadmillLanFailover();
      if (this.engine.state === 'running') this.treadLan.start();
      this.probeUpperMaster(true);
      if (this.rec) {
        this.rec.gpsSource = null;
        this.rec.manualPaceSource = null;
        this.rec.meta.runSource = 'smart';
        if (!this.rec.samples.some((x) => x.lat !== undefined)) delete this.rec.meta.outdoor;
        if (!this.guest) void putMeta(this.rec.meta);
      }
    } else if (src === 'manual') {
      this.treadLan?.stop();
      this.releaseAutoTread();
      void this.gps?.stop();
      this.gps = null;
      setRunGpsStatus('idle');
      this.lastManualPushSec = -1;
      resetTreadmillOdometer();
      if (this.rec) {
        this.rec.gpsSource = null;
        this.rec.manualPaceSource = (tSec) => this.resolveManualPace(tSec);
        this.rec.meta.runSource = 'manual';
        if (!this.rec.samples.some((x) => x.lat !== undefined)) delete this.rec.meta.outdoor;
        if (!this.guest) void putMeta(this.rec.meta);
      }
    } else {
      this.treadLan?.stop();
      this.releaseAutoTread();
      const freshGps = !this.gps;
      if (!this.gps) this.gps = new GpsTracker();
      if (this.rec && freshGps) this.gps.seed(this.rec.lastDist);
      void this.gps.start((st) => setRunGpsStatus(st));
      this.gps.setActive(this.engine.state === 'running');
      if (this.rec) {
        this.rec.manualPaceSource = null;
        this.rec.gpsWeightKg = getSettings().weightKg ?? 88.5;
        this.rec.gpsSource = (tNow) => this.gps?.track.sample(tNow) ?? null;
        this.rec.meta.outdoor = true;
        this.rec.meta.runSource = 'gps';
        if (!this.guest) void putMeta(this.rec.meta);
      }
    }
  }

  mount(): () => void {
    this.lastRunSource = this.runSource();
    ensureSensors({ bike: this.eq, useRunSource: this.eq === 'treadmill' });
    workoutKeepAlive.acquireScreen('hud');
    if (this.eq === 'treadmill') {
      this.treadDeck = new TreadmillDeckSession({
        isEligible: () => this.eq === 'treadmill' && this.runSource() === 'smart',
        onStatus: () => { if (!this.dead) this.paintAutoTreadPill(); },
        onCameOnline: () => {
          if (!this.dead && this.engine.state === 'running' && getSettings().autoTreadEnabled) {
            if (this.hrAuto?.status.state === 'manual_override') return;
            this.treadDeck?.resetDedupe();
            if (this.speedDetachedByOverride) {
              const curSeg = this.currentTreadSegment();
              if (curSeg?.incline != null) {
                const beltMoving = this.runSource() === 'smart' && bikeFresh() && (live.spd / 1.609344) >= 0.45;
                void this.treadDeck?.applyTarget(null, curSeg.incline, {
                  immediate: true,
                  force: true,
                  running: true,
                  beltMoving,
                });
              }
              this.syncNativeCardio(false);
              return;
            }
            this.pushAutoTreadTarget(this.currentTreadSegment(), { immediate: true, force: true });
            this.syncNativeCardio(false);
          }
        },
      });
      this.treadDeck.attach();
    }
    this.paintHud();
    if (this.eq === 'treadmill') this.syncTreadmillSourceMode();
    if (this.resumeId && !this.guest) void this.hydrateResume(this.resumeId);
    this.loop();
    this.offSettings = settingsChanged.on(() => {
      if (this.dead || this.eq !== 'treadmill') return;
      const nextSrc = this.runSource();
      if (nextSrc !== this.lastRunSource) {
        this.lastRunSource = nextSrc;
        this.syncTreadmillSourceMode();
        if (this.engine.state === 'running') this.syncNativeCardio(false);
        if (this.view === 'hud' && this.engine.state === 'ready') {
          this.paintHud();
        }
        this.loop();
      } else {
        this.paintAutoTreadPill();
      }
    });
    this.offSmooth = bikeFrame.on((f) => {
      const t = Date.now();
      this.cadAvg.push(t, f.cad);
      this.wAvg.push(t, f.w);
      this.spdAvg.push(t, f.spd / 1.609344);
    });
    this.timer = setInterval(() => this.loop(), 100);
    const bgTick = (): void => {
      if (appForeground() || this.engine.state !== 'running') return;
      const now = Date.now();
      if (now - this.lastBgDriveAt < 200) return;
      this.lastBgDriveAt = now;
      if (this.eq === 'treadmill' && this.runSource() === 'smart' && this.treadLan?.isActive() && !treadmillBleFresh(now)) {
        void this.treadLan.pollOnce(now);
      }
      this.loop();
    };
    const offBgHr = hrBeat.on(bgTick);
    const offBgBike = bikeFrame.on(bgTick);
    const offBgRelay = typeof nativeService.onNativeRelayTick === 'function'
      ? nativeService.onNativeRelayTick(bgTick)
      : () => {};
    this.offBgDrive = () => { offBgHr(); offBgBike(); offBgRelay(); };
    const vis = () => {
      if (!document.hidden && this.active) {
        void this.drainNativeTelemetry();
      }
    };
    const onResize = () => { this.tlGeom = null; };
    const unload = (e: BeforeUnloadEvent) => { if (this.active) e.preventDefault(); };
    this.offCardioSync = onNativeCardioSync((ev) => {
      if (this.dead) return;
      const syncTreadSeg = (segIdx: number): void => {
        if (this.eq !== 'treadmill' || segIdx < 0) return;
        const targetSeg = this.isFreeTread
          ? (segIdx >= 1 ? { kind: 'work' as const, incline: this.freestyle.runIncline } : null)
          : this.p.segments[segIdx];
        this.treadDeck?.resetDedupe();
        if (targetSeg?.incline != null && this.hrAuto && this.isHrAutoEligible()) {
          const isHrPhase = this.isFreeTread ? true : targetSeg.kind === 'steady';
          this.hrAuto.notifyCommandedIncline(targetSeg.incline, bikeFresh() ? live.incline : 0, Date.now(), {
            trackUsage: isHrPhase,
            resetUsageIfIdle: isHrPhase,
          });
          this.lastHrStatus = this.hrAuto.status;
        }
      };
      if (ev.action === 'preramp') {
        if (this.eq === 'treadmill' && ev.segIndex >= 0) {
          this.preRampedIndex = ev.segIndex;
          syncTreadSeg(ev.segIndex);
        }
      } else if (ev.action === 'transition') {
        if (ev.segIndex > this.nativeHandledIndex) this.nativeHandledIndex = ev.segIndex;
        if (this.preRampedIndex === ev.segIndex) this.preRampedIndex = -1;
        syncTreadSeg(ev.segIndex);
        if (this.eq === 'spin' && ev.watts > 0) {
          this.lastErgMode = 1;
          this.lastErgWatts = ev.watts;
          this.lastErgAt = Date.now();
          this.ergAcked = false;
        }
      } else if (ev.action === 'complete') {
        this.nativeHandledComplete = true;
      }
    });
    this.offSpinLink = spinLink.changed.on(() => {
      if (this.dead || this.eq !== 'spin' || this.engine.state !== 'running') return;
      const curId = spinLink.deviceId ?? '';
      if (curId && curId !== this.lastSyncedSpinId) {
        this.syncNativeCardio(false);
      }
    });
    document.addEventListener('visibilitychange', vis);
    window.addEventListener('resize', onResize);
    window.addEventListener('beforeunload', unload);
    return () => {
      this.dead = true;
      if (this.timer) clearInterval(this.timer);
      this.guard.dispose();
      this.pauseCtl?.dispose();
      this.pauseCtl = null;
      this.offFrame?.();
      this.offRec?.();
      this.offSmooth?.();
      this.offBgDrive?.();
      this.offChips?.();
      this.offCardioSync?.();
      this.offSpinLink?.();
      this.offSettings?.();
      this.treadLan?.stop();
      this.treadDeck?.dispose();
      this.treadDeck = null;
      void this.gps?.stop();
      setRunGpsStatus('idle');
      this.clearHoldRepeaters();
      this.closeTargetsSheet?.();
      this.closeTargetsSheet = null;
      this.closeHrSheet?.();
      this.closeHrSheet = null;
      audio.setMetronome(false, null);
      this.releaseErg();
      this.wbActive = false;
      this.lastWbPushAt = 0;
      this.lastWbSig = '';
      setWallboardCardioState(null);
      void workoutService.clearCardio();
      workoutKeepAlive.endWorkout('cardio');
      workoutKeepAlive.releaseScreen('hud');
      document.removeEventListener('visibilitychange', vis);
      window.removeEventListener('resize', onResize);
      window.removeEventListener('beforeunload', unload);
    };
  }

  private get active(): boolean {
    return this.engine.state === 'running' || this.engine.state === 'paused';
  }

  // ------------------------------------------------------------------ HUD markup

  /** One bar of the workout profile: width = duration, height + colour = intensity (% FTP). */
  private profileSeg(g: Segment, i: number): string {
    const b = profileBar(g, getSettings().ftp);
    const tip = g.mph != null
      ? `${g.label} · ${g.mph.toFixed(1)} mph${g.incline != null ? ` · ${g.incline.toFixed(1)}%` : ''}`
      : g.rpm == null
        ? `${g.label} · full rest`
        : `${g.label} · ${rpmTxt(g)} RPM${g.allOut ? ' · all out' : ` · ${segWatts(g)} · ${Math.round(b.pct)}% FTP`}`;
    return `<span class="tl-seg" data-i="${i}" title="${esc(tip)}" style="flex:${g.seconds} 1 0;height:${(b.h * 100).toFixed(1)}%;background:${b.color}"></span>`;
  }

  private paintHud(): void {
    const p = this.p;
    const segs = p.segments;
    const total = totalSeconds(p);
    const isTread = this.eq === 'treadmill';
    const isTreadCockpit = isTread;
    const isTreadFree = this.isFreeTread;
    const hasTlSegs = segs.length > 0 || isTreadFree;
    const initFreeSegs = isTreadFree ? freestyleToSegments(this.freestyle, 0, true) : [];
    const tl = segs.length
      ? `<div class="tl clickable" id="tl" role="button" tabindex="0" aria-label="View targets and setpoints">${segs.map((g, i) =>
          this.profileSeg(g, i)).join('')}${isTread ? '' : `<span class="tl-ftp" style="bottom:${FTP_LINE_H * 100}%"></span>`}<span class="tl-head" id="tlHead"></span></div>`
      : isTreadFree
        ? `<div class="tl" id="tl">${initFreeSegs.map((g, i) => this.profileSeg(g, i)).join('')}<span class="tl-head" id="tlHead"></span></div>`
        : `<div class="tl plain" id="tl"><span class="tl-fill" id="tlFill"></span></div>`;
    const overview = isTread
      ? 'avg --:-- /mi'
      : segs.length
        ? formatProgramOverview(p)
        : p.goal ? '' : 'No program';
    const goalCtl = p.goal
      ? `<div class="goal" id="goalCtl"><button data-goal="-1" aria-label="Less">−</button><div><b id="goalVal">${this.goal}</b> <small>${p.goal.unit}</small></div><button data-goal="1" aria-label="More">+</button></div>`
      : '';
    this.tlIndex = -2;
    this.tlReady = true;
    this.tlGeom = null;
    this.freeTlSig = '';
    this.freeTlSec = -1;
    const hasTrim = !isTread && this.sessionTarget != null;
    const hasFreeLvl = this.eq === 'spin' && !segs.length;
    const hasRepBar = canAdjustProgramReps(this.baseProgram);
    const hasGallowayRatio = isGallowayProgram(this.baseProgram);
    const initRatio = hasGallowayRatio ? detectGallowayRatio(segs, 0) : null;
    const trimStep = this.eq === 'spin' ? 5 : 1;
    const trimUnit = this.eq === 'spin' ? 'W' : 'RPM';
    const trimRow = hasTrim
      ? `<div class="trim" id="trimCtl">
          <button type="button" data-trim="-${trimStep}" aria-label="Lower target ${trimStep} ${trimUnit}">−${trimStep} ${trimUnit}</button>
          <button type="button" class="trim-mid" id="trimLbl" title="View targets and setpoints"></button>
          <button type="button" data-trim="${trimStep}" aria-label="Raise target ${trimStep} ${trimUnit}">+${trimStep} ${trimUnit}</button>
        </div>`
      : hasFreeLvl
      ? `<div class="trim" id="trimCtl">
          <button type="button" data-lvl="-2" aria-label="Lower resistance level">−2 Lvl</button>
          <button type="button" class="trim-mid" id="lvlLbl">GEAR LVL ${this.manualLvl}</button>
          <button type="button" data-lvl="2" aria-label="Raise resistance level">+2 Lvl</button>
        </div>`
      : '';
    const repRow = hasRepBar && hasGallowayRatio
      ? `<div class="trim rep-trim has-ratio" id="repCtl">
          <div class="rep-compact">
            <button type="button" id="repDec" data-rep="-1" aria-label="Remove 1 rep">−</button>
            <div class="rep-mid" id="repLbl"></div>
            <button type="button" id="repInc" data-rep="1" aria-label="Add 1 rep">+</button>
          </div>
          <div class="ratio-seg" id="ratioCtl" role="group" aria-label="Galloway run-walk ratio">
            ${GALLOWAY_RATIOS.map((r) => `<button type="button" data-ratio="${r.id}" class="${initRatio === r.id ? 'on' : ''}" aria-pressed="${initRatio === r.id ? 'true' : 'false'}">${r.id}</button>`).join('')}
          </div>
        </div>`
      : hasRepBar
      ? `<div class="trim rep-trim" id="repCtl">
          <button type="button" id="repDec" data-rep="-1" aria-label="Remove 1 rep">−1 REP</button>
          <div class="rep-mid" id="repLbl"></div>
          <button type="button" id="repInc" data-rep="1" aria-label="Add 1 rep">+1 REP</button>
        </div>`
      : '';

    const initMph = segs.length ? segs[0].mph : freestyleActiveMph(this.freestyle);
    const initIncline = segs.length ? (segs[0].incline ?? 0) : freestyleActiveIncline(this.freestyle);
    const initPh = isTreadFree ? (this.freestyle.mode === 'run' ? 'RUN' : 'REST') : 'READY';
    const initCd = segs.length
      ? mmss(segs[0].seconds)
      : isTreadFree && this.freestyle.mode === 'rest' && this.freestyle.restCountdownSec != null
        ? mmss(this.freestyle.restCountdownSec)
        : '0:00';
    const initCdLbl = segs.length
      ? `/ ${mmss(segs[0].seconds)}`
      : isTreadFree && this.freestyle.mode === 'rest' && this.freestyle.restCountdownSec != null
        ? `/ ${mmss(this.freestyle.restCountdownSec)}`
        : '';

    const treadCockpitHtml = isTreadCockpit
      ? `<div class="tread-now" id="banner">
          <div class="tn-top">
            <div class="tn-phase">
              <span class="ph" id="ph">${initPh}</span>
              <span class="tag" id="tag"></span>
            </div>
            <span class="tn-status" id="tnStatus">START SPEED</span>
          </div>
          <div class="tn-speed-ctl">
            <button type="button" class="tn-step" data-tspd="-${TREAD_SPEED_STEP}" aria-label="Decrease speed 0.1 mph">−</button>
            <div class="tn-speed">
              <b class="tn-mph" id="tnMph">${initMph != null ? initMph.toFixed(1) : '--'}</b>
              <span class="tn-unit">MPH</span>
            </div>
            <button type="button" class="tn-step" data-tspd="${TREAD_SPEED_STEP}" aria-label="Increase speed 0.1 mph">+</button>
          </div>
          <div class="tn-pills">
            <span class="tn-pill" id="tnPace"></span>
            <span class="tn-pill tn-grade-ctl" id="tnGradeWrap">
              <button type="button" class="tn-gbtn" data-tinc="-${TREAD_INCLINE_STEP}" aria-label="Decrease grade 0.5%">−</button>
              <span id="tnGrade">${initIncline.toFixed(1)}%</span>
              <button type="button" class="tn-gbtn" data-tinc="${TREAD_INCLINE_STEP}" aria-label="Increase grade 0.5%">+</button>
            </span>
            <button type="button" class="tn-pill tn-auto" id="tnAuto" hidden aria-label="Toggle Auto-Tread control">AUTO ON</button>
          </div>
          <button type="button" class="tn-hrbar" id="tnHrAuto" hidden aria-label="Configure HR Auto-Incline"></button>
          <div class="tn-clock-ctl${isTreadFree && this.freestyle.mode === 'run' ? ' open-clock' : ''}" id="tnClockCtl">
            <button type="button" class="tn-tbtn" id="tnTimeDec" data-ttime="-${TREAD_TIME_STEP}" aria-label="Subtract 15 seconds">−15s</button>
            <div class="tn-clock">
              <b class="cd" id="cd">${initCd}</b>
              <small id="cdLabel"${initCdLbl.startsWith('/') ? ' class="cd-tot"' : ''}>${initCdLbl}</small>
              ${isTreadFree ? '<button type="button" class="tn-inf" id="tnInf" aria-label="Toggle open-ended rest">∞</button>' : ''}
            </div>
            <button type="button" class="tn-tbtn" id="tnTimeInc" data-ttime="${TREAD_TIME_STEP}" aria-label="Add 15 seconds">+15s</button>
          </div>
          <div class="tn-prog"><i id="tnProgFill"></i></div>
        </div>
        ${isTreadFree
          ? `<button type="button" class="tread-next tread-toggle" id="treadNext" data-stage="idle">
              <div class="tx-l">
                <span class="tx-kicker" id="txKicker">TAP FOR REST</span>
                <b class="tx-phase" id="txPhase"></b>
                <span class="tx-meta" id="txMeta"></span>
              </div>
              <div class="tx-r" id="txRight">
                <span class="tx-arrow" id="txArrow"></span>
                <b class="tx-mph" id="txMph"></b>
                <span class="tx-unit">MPH</span>
              </div>
            </button>`
          : `<div class="tread-next" id="treadNext" data-stage="idle">
              <div class="tx-l">
                <span class="tx-kicker" id="txKicker">THEN</span>
                <b class="tx-phase" id="txPhase"></b>
                <span class="tx-meta" id="txMeta"></span>
              </div>
              <div class="tx-r" id="txRight">
                <span class="tx-arrow" id="txArrow"></span>
                <b class="tx-mph" id="txMph"></b>
                <span class="tx-unit">MPH</span>
              </div>
            </div>`}`
      : `<div class="banner" id="banner">
          <span class="ph" id="ph">READY</span><span class="tag" id="tag"></span><span class="tgt" id="tgt"></span>
        </div>
        ${trimRow}
        ${repRow}
        <div class="big">
          <small id="cdLabel">${segs.length ? 'NEXT TRANSITION' : p.goal ? (p.goal.type === 'time' ? 'TIME LEFT' : 'CAL TO GO') : 'ELAPSED'}</small>
          <div class="cd" id="cd">${segs.length ? mmss(segs[0].seconds) : p.goal?.type === 'time' ? mmss(this.goal * 60) : p.goal ? String(this.goal) : '0:00'}</div>
          <div class="next" id="next">${segs.length ? `FIRST UP: ${esc(segs[0].label)}` : '&nbsp;'}</div>
        </div>
        ${goalCtl}
        <div class="cue" id="cue">&nbsp;</div>
        <div class="gauge" id="gauge"><span class="g-zone" id="gZone"></span><span class="g-hizone" id="gHiZone"></span><span class="g-mid"></span><span class="g-mark lo" id="gLo"><em id="gLoLbl"></em></span><span class="g-mark hi" id="gHi"><em id="gHiLbl"></em></span><span class="g-needle" id="gNeedle"></span></div>`;

    const initPlanMi = isTread ? plannedDistanceMiles(p) : 0;
    const stripHtml = isTread
      ? `<div class="strip-2col">
          <div class="st2-card">
            <div class="st2-pair">
              <span class="st2-up" id="sEl">0:00</span>
              ${segs.length ? `<span class="st2-sep">/</span><span class="st2-down" id="sTot">${hms(total)}</span>` : ''}
            </div>
            ${segs.length ? `<span class="st2-sub"><b id="sLeft">−${hms(total)}</b> left</span>` : ''}
          </div>
          <div class="st2-card">
            <div class="st2-pair">
              <span class="st2-up"><span id="sCal">0.00</span>${segs.length ? '' : '<span class="st2-unit">mi</span>'}</span>
              ${segs.length ? `<span class="st2-sep">/</span><span class="st2-down"><span id="sDistTot">${initPlanMi.toFixed(2)}</span><span class="st2-unit">mi</span></span>` : ''}
            </div>
            ${segs.length ? `<span class="st2-sub"><b id="sDistLeft">−${initPlanMi.toFixed(2)} mi</b> left</span>` : ''}
          </div>
        </div>`
      : `<div class="strip">
          <div><small>ELAPSED</small><b id="sEl">0:00</b></div>
          <div><small>${segs.length ? 'LEFT' : 'MAX W'}</small><b id="sLeft">${segs.length ? mmss(total) : '0'}</b></div>
          <div><small>AVG W</small><b id="sAvg">0</b></div>
          <div><small>KCAL</small><b id="sCal">0</b></div>
          <div><small>${p.zone === 'Z5' ? 'Z5 BANK' : 'DIST MI'}</small><b id="sX">${p.zone === 'Z5' ? '0:00' : '0.00'}</b></div>
        </div>`;

    const src = this.runSource();
    const speedTileLbl = isTread
      ? (src === 'manual' ? 'SET SPEED' : src === 'gps' ? 'GPS SPEED' : 'BELT SPEED')
      : 'POWER';
    const incTileLbl = isTread ? (src === 'gps' ? 'ELEV GAIN' : 'INCLINE') : 'CADENCE';
    const incTileInit = isTread ? (src === 'gps' ? '+0 ft' : '0.0%') : '0';
    const incSubInit = isTread ? (src === 'gps' ? 'GPS' : 'grade') : 'rpm';

    this.root.innerHTML = `<div class="hud${this.guest ? ' guest' : ''}${isTread ? ' tread' : ''}${isTreadCockpit ? ' tread-plan' : ''}${isTreadFree ? ' tread-free' : ''}">
      <div class="hud-wash" id="hudWash" data-stage="idle" data-tone="neutral" aria-hidden="true"></div>
      ${topbar({ back: this.guest ? `#/${this.eq}` : '#/', title: this.guest ? `Guest · ${p.name}` : p.name, bike: true, room: !(isTread && src === 'gps'), more: segs.length > 0 })}
      <div class="hud-beacon" id="hudBeacon" data-stage="idle" data-tone="neutral" aria-hidden="true">
        <div class="hb-wing hb-l"><i data-idx="4"></i><i data-idx="3"></i><i data-idx="2"></i><i data-idx="1"></i><i data-idx="0"></i></div>
        <div class="hb-gap"></div>
        <div class="hb-wing hb-r"><i data-idx="0"></i><i data-idx="1"></i><i data-idx="2"></i><i data-idx="3"></i><i data-idx="4"></i></div>
      </div>
      ${this.guest ? '<div class="guest-strip">GUEST MODE · FIXED TIMERS · NO UPLOAD</div>' : ''}
      <div class="hud-top">
        <div class="overview"><span id="ovText">${overview}</span><span id="ovRight"></span></div>
        ${tl}
      </div>
      ${isTreadCockpit ? repRow : ''}
      ${treadCockpitHtml}
      <div class="tiles3">
        <div class="metric" id="mHr"><small>HEART RATE</small><b id="hr">--</b><em id="hrSub">bpm</em></div>
        <div class="metric" id="mW"><small>${speedTileLbl}</small><b id="w">${isTread ? '0.0' : '0'}</b><em id="wSub">${isTread ? 'mph' : 'watts'}</em></div>
        <div class="metric" id="mCad"><small>${incTileLbl}</small><b id="cad">${incTileInit}</b><em id="cadSub">${incSubInit}</em></div>
      </div>
      ${stripHtml}
      ${isTreadCockpit ? '' : ''}
      <div class="ctrl">
        <button class="metro" id="metro" aria-label="${isTread ? 'Toggle transition chime' : 'Toggle metronome'}">${ICON.note}<span id="metroTxt">${isTread ? (getSettings().chime ? 'CHIME ON' : 'CHIME OFF') : (getSettings().metroEnabled ? (getSettings().metroMode === 'whole' ? 'ON' : 'ARMED') : 'OFF')}</span></button>
        <button class="skip" id="skip" hidden>SKIP</button>
        <button class="go" id="go">START</button>
      </div>
      <div class="rt-note" id="sigNote"></div>
    </div>
    <div class="modal" id="pauseModal" hidden>
      <div class="sheet" role="dialog" aria-modal="true"><h2 id="pauseTitle">Paused</h2><p id="pauseSub"></p>
        <button class="btn primary big" id="resume">Resume</button>
        <button class="btn alt big" id="resumeAlt" hidden></button>
        <div class="pause-sep" aria-hidden="true"></div>
        <button class="btn big" id="finish">Finish workout</button>
        <button class="btn danger big" id="discardHud">Discard workout</button></div></div>
    <div class="modal" id="doneModal" hidden>
      <div class="sheet" role="dialog" aria-modal="true"><h2>Workout complete 🎉</h2><p>Nice work. Finish to rate it and save.</p>
        <button class="btn primary big" id="doneFinish">Finish &amp; rate</button>
        <button class="btn big" id="doneKeep">${isTread ? 'Keep running' : 'Keep riding'}</button></div></div>`;

    const q = (id: string) => this.root.querySelector<HTMLElement>('#' + id)!;
    this.el = {} as Record<string, HTMLElement>;
    const baseIds = ['banner', 'ph', 'tag', 'cdLabel', 'cd', 'mHr', 'mW', 'mCad',
      'hr', 'hrSub', 'w', 'wSub', 'cad', 'cadSub', 'sEl', 'sCal', 'metro', 'metroTxt', 'go', 'pauseModal',
      'pauseTitle', 'pauseSub', 'resume', 'resumeAlt', 'doneModal', 'ovText', 'ovRight', 'tl', 'sigNote', 'skip', 'hudWash', 'hudBeacon'];
    for (const id of baseIds) this.el[id] = q(id);
    if (isTread) {
      if (segs.length) {
        this.el.sTot = q('sTot');
        this.el.sLeft = q('sLeft');
        this.el.sDistTot = q('sDistTot');
        this.el.sDistLeft = q('sDistLeft');
      }
    } else {
      for (const id of ['sLeft', 'sAvg', 'sX']) this.el[id] = q(id);
    }
    this.beaconCells = [...this.el.hudBeacon.querySelectorAll<HTMLElement>('i[data-idx]')];
    if (isTreadCockpit) {
      for (const id of ['tnStatus', 'tnMph', 'tnPace', 'tnGrade', 'tnGradeWrap', 'tnAuto', 'tnHrAuto', 'tnClockCtl', 'tnTimeDec', 'tnTimeInc', 'tnProgFill', 'treadNext', 'txKicker', 'txPhase', 'txMeta', 'txRight', 'txArrow', 'txMph']) {
        this.el[id] = q(id);
      }
      if (isTreadFree) this.el.tnInf = q('tnInf');
    } else {
      for (const id of ['tgt', 'next', 'cue', 'gauge', 'gZone', 'gHiZone', 'gLo', 'gLoLbl', 'gHi', 'gHiLbl', 'gNeedle']) {
        this.el[id] = q(id);
      }
    }
    if (hasTlSegs) this.el.tlHead = q('tlHead');
    else this.el.tlFill = q('tlFill');
    if (hasTrim) this.el.trimLbl = q('trimLbl');
    if (hasFreeLvl) this.el.lvlLbl = q('lvlLbl');
    if (hasRepBar) {
      this.el.repLbl = q('repLbl');
      this.el.repDec = q('repDec');
      this.el.repInc = q('repInc');
    }
    this.ratioBtns = hasGallowayRatio
      ? [...this.root.querySelectorAll<HTMLButtonElement>('#ratioCtl button[data-ratio]')]
      : [];

    this.offChips?.();
    this.offChips = wireChips(this.root);
    this.tlSegEls = [...(this.el.tl?.querySelectorAll<HTMLElement>('.tl-seg') ?? [])];
    this.tlGeom = null;
    this.rebuildWallboardProfileSegs();
    this.bind();
  }

  private clearHoldRepeaters(): void {
    for (const off of this.holdCleanups) off();
    this.holdCleanups = [];
  }

  private wireHoldRepeat(btn: HTMLElement, stepFn: () => void): void {
    let delayId: ReturnType<typeof setTimeout> | null = null;
    let repeatId: ReturnType<typeof setInterval> | null = null;
    let lastPointerAt = 0;

    const stop = (): void => {
      if (delayId) { clearTimeout(delayId); delayId = null; }
      if (repeatId) { clearInterval(repeatId); repeatId = null; }
    };

    const onPointerDown = (e: PointerEvent): void => {
      if (e.button !== 0) return;
      if ((btn as HTMLButtonElement).disabled) return;
      e.preventDefault();
      lastPointerAt = Date.now();
      stop();
      stepFn();
      if (getSettings().haptics) buzz([15]);
      delayId = setTimeout(() => {
        repeatId = setInterval(() => {
          if ((btn as HTMLButtonElement).disabled) { stop(); return; }
          stepFn();
        }, 110);
      }, 380);
    };

    const onClick = (): void => {
      if (Date.now() - lastPointerAt < 600) return;
      if ((btn as HTMLButtonElement).disabled) return;
      stepFn();
    };

    btn.addEventListener('pointerdown', onPointerDown);
    btn.addEventListener('pointerup', stop);
    btn.addEventListener('pointercancel', stop);
    btn.addEventListener('pointerleave', stop);
    btn.addEventListener('click', onClick);
    window.addEventListener('blur', stop);
    this.holdCleanups.push(() => {
      stop();
      btn.removeEventListener('pointerdown', onPointerDown);
      btn.removeEventListener('pointerup', stop);
      btn.removeEventListener('pointercancel', stop);
      btn.removeEventListener('pointerleave', stop);
      btn.removeEventListener('click', onClick);
      window.removeEventListener('blur', stop);
    });
  }

  private rebuildTimelineDom(): void {
    const tl = this.el.tl;
    const head = this.el.tlHead;
    if (!tl || !head) return;
    tl.querySelectorAll('.tl-seg').forEach((n) => n.remove());
    head.insertAdjacentHTML('beforebegin', this.p.segments.map((g, i) => this.profileSeg(g, i)).join(''));
    this.tlSegEls = [...tl.querySelectorAll<HTMLElement>('.tl-seg')];
    this.tlGeom = null;
    this.tlIndex = -2;
    this.tlReady = true;
    this.refreshProfileBars();
  }

  private refreshFreestyleTimeline(force = false, elapsed = 0): void {
    if (!this.isFreeTread || !this.el.tl || !this.el.tlHead) return;
    const ready = this.engine.state === 'ready';
    const secInt = Math.floor(elapsed);
    const sig = `${ready ? 'r' : 'a'}:${this.freestyle.mode}:${this.freestyle.runMph}:${this.freestyle.runIncline}:${this.freestyle.restMph}:${this.freestyle.restIncline}:${this.freestyle.restCountdownSec ?? 'inf'}:${this.freestyle.history.length}`;
    if (!force && sig === this.freeTlSig && (ready || secInt === this.freeTlSec)) return;
    this.freeTlSig = sig;
    this.freeTlSec = secInt;
    const segs = freestyleToSegments(this.freestyle, elapsed, ready);
    const tl = this.el.tl;
    const head = this.el.tlHead;
    tl.querySelectorAll('.tl-seg').forEach((n) => n.remove());
    head.insertAdjacentHTML('beforebegin', segs.map((g, i) => this.profileSeg(g, i)).join(''));
    const curIdx = segs.length - 1;
    this.tlSegEls = [...tl.querySelectorAll<HTMLElement>('.tl-seg')];
    this.tlGeom = null;
    this.tlSegEls.forEach((el, i) => {
      el.classList.toggle('past', !ready && i < curIdx);
      el.classList.toggle('cur', !ready && i === curIdx);
    });
    const ftp = getSettings().ftp;
    this.wbProfileSegs = segs.map((g) => {
      const b = profileBar(g, ftp);
      return { sec: g.seconds, h: Number(b.h.toFixed(3)), color: b.color };
    });
    if (this.el.ovText && !this.isFreeTread) {
      const distMi = (this.rec?.lastDist ?? 0) / 1609.344;
      this.el.ovText.textContent = ready
        ? 'FREESTYLE · OPEN'
        : `FREESTYLE · ${this.freestyle.runCount} ${this.freestyle.runCount === 1 ? 'RUN' : 'RUNS'}${distMi >= 0.005 ? ` · ${fmtMiles(distMi)}` : ''}`;
    }
  }

  private rebuildWallboardProfileSegs(): void {
    const ftp = getSettings().ftp;
    const segs = this.isFreeTread
      ? freestyleToSegments(this.freestyle, this.engine.elapsed(Date.now()), this.engine.state === 'ready')
      : this.p.segments;
    this.wbProfileSegs = segs.map((g) => {
      const b = profileBar(g, ftp);
      return { sec: g.seconds, h: Number(b.h.toFixed(3)), color: b.color };
    });
  }

  private refreshProfileBars(): void {
    const ftp = getSettings().ftp;
    this.tlSegEls.forEach((el, i) => {
      const g = this.p.segments[i];
      if (!g) return;
      const b = profileBar(g, ftp);
      el.style.flex = `${g.seconds} 1 0`;
      el.style.height = `${(b.h * 100).toFixed(1)}%`;
      el.style.background = b.color;
      el.title = g.mph != null
        ? `${g.label} · ${g.mph.toFixed(1)} mph${g.incline != null ? ` · ${g.incline.toFixed(1)}%` : ''}`
        : g.rpm == null
          ? `${g.label} · full rest`
          : `${g.label} · ${rpmTxt(g)} RPM${g.allOut ? ' · all out' : ` · ${segWatts(g)} · ${Math.round(b.pct)}% FTP`}`;
    });
    this.tlGeom = null;
    if (this.el.ovText && this.p.segments.length && this.eq !== 'treadmill') {
      this.el.ovText.textContent = formatProgramOverview(this.p);
    }
    this.rebuildWallboardProfileSegs();
  }

  private adjustTreadSpeed(delta: number): void {
    const now = Date.now();
    if (this.isFreeTread) {
      const res = adjustFreestyleSpeed(this.freestyle, delta);
      if (!res.changed) return;
      this.freestyle = res.state;
      updateSettings({ freestyleTread: freestylePrefsFromState(this.freestyle) });
      if (this.rec && !this.guest) {
        this.rec.meta.freestyleState = this.freestyle;
        void putMeta(this.rec.meta);
      }
      this.hrAuto?.notifyManualSpeed(now);
      this.refreshFreestyleTimeline(true, this.active ? this.engine.elapsed(now) : 0);
    if (this.engine.state === 'running') {
      this.preRampedIndex = -1;
      this.freePreRampedBlockStart = -1;
      this.pushAutoTreadTarget(this.currentTreadSegment(now), { immediate: false });
      if (this.freestyle.mode === 'rest' && this.freestyle.restCountdownSec != null) {
        this.syncNativeCardio(false, now);
      }
    }
      this.loop();
      return;
    }
    const idx = this.engine.state === 'ready' ? 0 : Math.max(0, this.engine.locate(now).index);
    const res = adjustPlannedTreadSpeed(this.p.segments, idx, delta);
    if (!res.changed) return;
    this.p = { ...this.p, segments: res.segments };
    this.engine.setProgram(this.p);
    if (res.kind === 'work' || res.kind === 'steady') this.sessionTarget = res.nextMph;
    if (this.rec && !this.guest) {
      this.rec.meta.customSegments = this.p.segments;
      void putMeta(this.rec.meta);
    }
    this.refreshProfileBars();
    this.hrAuto?.notifyManualSpeed(now);
    if (this.engine.state === 'running') {
      this.preRampedIndex = -1;
      this.pushAutoTreadTarget(this.currentTreadSegment(now), { immediate: false });
      this.syncNativeCardio(false, now);
    }
    this.loop();
  }

  private adjustTreadIncline(delta: number): void {
    const now = Date.now();
    if (this.isFreeTread) {
      const res = adjustFreestyleIncline(this.freestyle, delta);
      if (!res.changed) return;
      this.freestyle = res.state;
      updateSettings({ freestyleTread: freestylePrefsFromState(this.freestyle) });
      if (this.rec && !this.guest) {
        this.rec.meta.freestyleState = this.freestyle;
        void putMeta(this.rec.meta);
      }
      if (this.freestyle.mode === 'run' && this.hrAuto && this.isHrAutoEligible()) {
        if (this.hrAuto.status.state === 'manual_override') this.speedDetachedByOverride = true;
        this.hrAuto.notifyManualIncline(this.freestyle.runIncline, bikeFresh() ? live.incline : this.freestyle.runIncline, now);
        this.syncHrAutoMeta();
      }
      this.refreshFreestyleTimeline(true, this.active ? this.engine.elapsed(now) : 0);
      if (this.engine.state === 'running') {
        this.preRampedIndex = -1;
        this.freePreRampedBlockStart = -1;
        const beltMoving = this.runSource() === 'smart' && bikeFresh() && (live.spd / 1.609344) >= 0.45;
        void this.treadDeck?.applyTarget(null, freestyleActiveIncline(this.freestyle), {
          immediate: false,
          running: true,
          beltMoving,
        });
        if (this.freestyle.mode === 'rest' && this.freestyle.restCountdownSec != null) {
          this.syncNativeCardio(false, now);
        }
      }
      this.loop();
      return;
    }
    const idx = this.engine.state === 'ready' ? 0 : Math.max(0, this.engine.locate(now).index);
    const res = adjustPlannedTreadIncline(this.p.segments, idx, delta);
    if (!res.changed) return;
    this.p = { ...this.p, segments: res.segments };
    this.engine.setProgram(this.p);
    if (this.p.segments[idx]?.kind === 'steady' && this.hrAuto && this.isHrAutoEligible()) {
      if (this.hrAuto.status.state === 'manual_override') this.speedDetachedByOverride = true;
      this.hrAuto.notifyManualIncline(res.nextIncline, bikeFresh() ? live.incline : res.nextIncline, now);
      this.syncHrAutoMeta();
    }
    if (this.rec && !this.guest) {
      this.rec.meta.customSegments = this.p.segments;
      void putMeta(this.rec.meta);
    }
    this.refreshProfileBars();
    if (this.engine.state === 'running') {
      this.preRampedIndex = -1;
      const beltMoving = this.runSource() === 'smart' && bikeFresh() && (live.spd / 1.609344) >= 0.45;
      void this.treadDeck?.applyTarget(null, res.nextIncline, {
        immediate: false,
        running: true,
        beltMoving,
      });
      this.syncNativeCardio(false, now);
    }
    this.loop();
  }

  private adjustTreadDuration(deltaSec: number): void {
    const now = Date.now();
    const ready = this.engine.state === 'ready';
    if (this.isFreeTread) {
      if (this.freestyle.mode !== 'rest') return;
      const elapsed = this.active ? this.engine.elapsed(now) : 0;
      const intoSec = this.active ? Math.max(0, elapsed - this.freestyle.blockStartSec) : 0;
      const res = adjustFreestyleRestTime(this.freestyle, deltaSec, intoSec, this.active);
      if (!res.changed) return;
      const wasPreRamped = this.freePreRampedBlockStart === this.freestyle.blockStartSec;
      this.freestyle = res.state;
      this.freeWarnedBlockStart = -1;
      this.freePreRampedBlockStart = -1;
      updateSettings({ freestyleTread: freestylePrefsFromState(this.freestyle) });
      if (this.rec && !this.guest) {
        this.rec.meta.freestyleState = this.freestyle;
        void putMeta(this.rec.meta);
      }
      this.refreshFreestyleTimeline(true, elapsed);
      if (this.engine.state === 'running') {
        if (wasPreRamped && deltaSec > 0) {
          this.pushAutoTreadTarget(this.currentTreadSegment(now), { immediate: true, force: true });
        }
        this.syncNativeCardio(false, now);
      }
      this.loop();
      return;
    }
    const loc = ready ? null : this.engine.locate(now);
    const idx = ready ? 0 : Math.max(0, loc!.index);
    const intoSec = ready ? 0 : loc!.into;
    const res = adjustPlannedTreadDuration(this.p.segments, idx, deltaSec, intoSec, ready);
    if (!res.changed) return;
    const wasPreRamped = this.preRampedIndex === idx + 1;
    this.preRampedIndex = -1;
    this.p = { ...this.p, segments: res.segments };
    this.engine.setProgram(this.p);
    if (this.rec && !this.guest) {
      this.rec.meta.customSegments = this.p.segments;
      void putMeta(this.rec.meta);
    }
    this.refreshProfileBars();
    if (this.engine.state === 'running') {
      if (wasPreRamped && deltaSec > 0) {
        this.pushAutoTreadTarget(this.currentTreadSegment(now), { immediate: true, force: true });
      }
      this.syncNativeCardio(false, now);
    }
    this.loop();
  }

  private toggleFreestyle(): void {
    if (!this.isFreeTread) return;
    const now = Date.now();
    const active = this.active;
    const elapsed = active ? this.engine.elapsed(now) : 0;
    this.freestyle = toggleFreestyleMode(this.freestyle, elapsed, active);
    this.freeWarnedBlockStart = -1;
    this.freePreRampedBlockStart = -1;
    this.nativeHandledIndex = -1;
    this.lockSince = null;
    if (active && this.engine.state === 'running') this.lastBeaconTransitionAt = now;
    if (this.rec && !this.guest) {
      this.rec.meta.freestyleState = this.freestyle;
      void putMeta(this.rec.meta);
    }
    if (active && getSettings().haptics) buzz([60]);
    this.refreshFreestyleTimeline(true, elapsed);
    if (this.engine.state === 'running') {
      if (this.freestyle.mode === 'run' && this.hrAuto && this.isHrAutoEligible()) {
        this.hrAuto.notifyCommandedIncline(this.freestyle.runIncline, bikeFresh() ? live.incline : 0, now);
      }
      this.pushAutoTreadTarget(this.currentTreadSegment(now), { immediate: true, force: true });
      this.syncNativeCardio(false, now);
    }
    this.loop();
  }

  private toggleFreestyleOpenEnded(): void {
    if (!this.isFreeTread || this.freestyle.mode !== 'rest') return;
    const now = Date.now();
    const active = this.active;
    const elapsed = active ? this.engine.elapsed(now) : 0;
    const intoSec = active ? Math.max(0, elapsed - this.freestyle.blockStartSec) : 0;
    this.freestyle = toggleFreestyleRestOpenEnded(this.freestyle, intoSec, active);
    this.freeWarnedBlockStart = -1;
    this.freePreRampedBlockStart = -1;
    this.nativeHandledIndex = -1;
    updateSettings({ freestyleTread: freestylePrefsFromState(this.freestyle) });
    if (this.rec && !this.guest) {
      this.rec.meta.freestyleState = this.freestyle;
      void putMeta(this.rec.meta);
    }
    this.refreshFreestyleTimeline(true, elapsed);
    if (this.engine.state === 'running') this.syncNativeCardio(false, now);
    this.loop();
  }

  private adjustSessionReps(delta: 1 | -1): void {
    const ready = this.engine.state === 'ready';
    const loc = ready ? { index: -1, into: 0 } : this.engine.locate(Date.now());
    const res = adjustProgramReps(this.p, delta, {
      activeIndex: loc.index,
      intoSec: loc.into,
      ready,
      defaultReps: this.defaultReps,
    });
    if (!res.changed) return;
    this.p = res.program;
    this.engine.setProgram(this.p);
    if (this.rec && !this.guest) {
      this.rec.meta.customSegments = this.p.segments;
      void putMeta(this.rec.meta);
    }
    this.rebuildTimelineDom();
    if (this.engine.state === 'running') this.syncNativeCardio(false);
    this.loop();
  }

  private setGallowayRatio(ratio: GallowayRatio): void {
    if (!isGallowayProgram(this.baseProgram)) return;
    const now = Date.now();
    const ready = this.engine.state === 'ready';
    const loc = ready ? { index: 0, into: 0 } : this.engine.locate(now);
    const res = switchGallowayRatio(this.p.segments, Math.max(0, loc.index), loc.into, ready, ratio);
    if (!res.changed) return;
    this.p = { ...this.p, segments: res.segments };
    this.engine.setProgram(this.p);
    if (this.rec && !this.guest) {
      this.rec.meta.customSegments = this.p.segments;
      void putMeta(this.rec.meta);
    }
    if (getSettings().haptics) buzz([20]);
    this.preRampedIndex = -1;
    this.rebuildTimelineDom();
    if (this.engine.state === 'running') {
      this.pushAutoTreadTarget(this.currentTreadSegment(now), { immediate: false });
      this.syncNativeCardio(false, now);
    }
    this.loop();
  }

  private setSessionTarget(nextTarget: number): void {
    if (this.sessionTarget == null) return;
    const clamped = clampProgramTarget(this.baseProgram, nextTarget);
    if (clamped === this.sessionTarget) return;
    this.sessionTarget = clamped;
    const fromIndex = this.engine.state === 'ready' ? 0 : Math.max(0, this.engine.locate(Date.now()).index);
    this.p = applyProgramTarget(this.p, this.sessionTarget, fromIndex);
    this.engine.setProgram(this.p);
    if (this.rec && !this.guest && !this.isFreeTread && this.p.segments.length) {
      this.rec.meta.customSegments = this.p.segments;
      void putMeta(this.rec.meta);
    }
    this.refreshProfileBars();
    if (this.engine.state === 'running') {
      this.preRampedIndex = -1;
      this.pushAutoTreadTarget(this.currentTreadSegment(), { immediate: false });
      this.syncNativeCardio(false);
    }
    this.loop();
  }

  private applySessionSetpoints(nextTarget: number | null, phaseOverrides: ProgramPhaseOverrides): void {
    const now = Date.now();
    const ready = this.engine.state === 'ready';
    const loc = ready ? { index: 0, into: 0 } : this.engine.locate(now);
    const fromIndex = ready ? 0 : Math.max(0, loc.index);
    const clampedTarget = nextTarget != null ? clampProgramTarget(this.baseProgram, nextTarget) : this.sessionTarget;
    if (clampedTarget != null) this.sessionTarget = clampedTarget;
    const prevSegNow = this.currentTreadSegment(now);
    this.p = applyProgramPhaseOverrides(this.p, clampedTarget, phaseOverrides, fromIndex, {
      activeIndex: ready ? -1 : loc.index,
      intoSec: ready ? 0 : loc.into,
      resetToBase: this.baseProgram,
    });
    this.engine.setProgram(this.p);
    if (this.rec && !this.guest && !this.isFreeTread && this.p.segments.length) {
      this.rec.meta.customSegments = this.p.segments;
      void putMeta(this.rec.meta);
    }
    this.preRampedIndex = -1;
    this.refreshProfileBars();
    if (this.hrAuto && this.isHrAutoEligible()) {
      const segNow = ready
        ? (this.p.segments.find((g) => g.kind === 'steady') ?? this.currentTreadSegment(now))
        : this.currentTreadSegment(now);
      if (!ready && segNow?.kind === 'steady') {
        if (segNow.incline != null && segNow.incline !== prevSegNow?.incline) {
          this.hrAuto.notifyManualIncline(segNow.incline, bikeFresh() ? live.incline : segNow.incline, now);
        } else if (segNow.mph != null && segNow.mph !== prevSegNow?.mph) {
          this.hrAuto.notifyManualSpeed(now);
        } else if (segNow.incline != null) {
          this.hrAuto.notifyCommandedIncline(segNow.incline, bikeFresh() ? live.incline : 0, now);
        }
        this.syncHrAutoMeta();
      } else if (segNow?.incline != null) {
        this.hrAuto.notifyCommandedIncline(segNow.incline, bikeFresh() ? live.incline : 0, now, {
          trackUsage: !ready && segNow.kind === 'steady',
          resetUsageIfIdle: ready,
        });
      }
      this.lastHrStatus = this.hrAuto.status;
    }
    if (this.engine.state === 'running') {
      this.pushAutoTreadTarget(this.currentTreadSegment(now), { immediate: false });
      this.syncNativeCardio(false, now);
    }
    this.loop();
  }

  private openTargetsSheet(): void {
    if (!this.p.segments.length) return;
    this.closeTargetsSheet?.();
    this.closeTargetsSheet = openProgramTargetsSheet({
      baseProgram: this.baseProgram,
      liveProgram: this.p,
      mode: 'hud',
      guest: this.guest,
      currentTarget: this.sessionTarget,
      currentPhaseOverrides: extractProgramPhaseOverrides(this.baseProgram, this.p),
      onApplyToday: (val, phaseOv) => this.applySessionSetpoints(val, phaseOv),
      onSaveDefault: (val, phaseOv) => {
        if (val != null) {
          this.storedTarget = val;
          this.initialTarget = val;
        }
        this.applySessionSetpoints(val, phaseOv);
      },
    });
  }

  private bind(): void {
    this.clearHoldRepeaters();
    const on = (id: string, fn: () => void) => this.root.querySelector('#' + id)!.addEventListener('click', fn);
    on('skip', () => {
      const now = Date.now();
      if (this.engine.skip(now)) {
        if (this.rec && !this.guest) {
          this.rec.meta.releasedGates = this.engine.exportReleased();
          void putMeta(this.rec.meta);
        }
        this.preRampedIndex = -1;
        this.lastIndex = this.engine.locate(now).index;
        this.lockSince = null;
        const nextSeg = this.currentTreadSegment(now);
        if (nextSeg?.incline != null && this.hrAuto && this.isHrAutoEligible()) {
          const isHrPhase = this.isFreeTread ? this.freestyle.mode === 'run' : nextSeg.kind === 'steady';
          this.hrAuto.notifyCommandedIncline(nextSeg.incline, bikeFresh() ? live.incline : 0, now, {
            trackUsage: isHrPhase,
            resetUsageIfIdle: isHrPhase,
          });
          this.lastHrStatus = this.hrAuto.status;
        }
        this.pushAutoTreadTarget(nextSeg, { immediate: true, force: true });
        this.syncNativeCardio(false);
        if (getSettings().haptics) buzz([60]);
      }
      this.loop();
    });
    on('go', () => (this.engine.state === 'ready' ? this.start() : this.pause()));
    this.pauseCtl?.dispose();
    this.pauseCtl = new WorkoutPauseController({
      root: this.root,
      pauseModal: this.el.pauseModal,
      pauseTitle: this.el.pauseTitle,
      pauseSub: this.el.pauseSub,
      resumeBtn: this.el.resume,
      resumeAltBtn: this.el.resumeAlt,
      finishBtn: this.root.querySelector<HTMLElement>('#finish')!,
      discardBtn: this.root.querySelector<HTMLElement>('#discardHud')!,
      doneModal: this.el.doneModal,
      doneFinishBtn: this.root.querySelector<HTMLElement>('#doneFinish'),
      doneKeepBtn: this.root.querySelector<HTMLElement>('#doneKeep'),
      isActive: () => this.active,
      onPauseRequest: () => this.pause(),
      onResume: () => this.resume(),
      onResumeAlt: () => this.resumeWithAlt(),
      onFinish: () => this.finish(),
      onDiscard: () => this.discardActive(),
      onDoneFinish: () => this.finish(),
      onDoneKeep: () => {
        this.engine.resume(Date.now());
        const src = this.runSource();
        if (src === 'smart') this.treadLan?.start();
        else if (src === 'gps') this.gps?.setActive(true);
        this.nativeScheduleActive = false;
        void workoutService.clearCardio();
      },
      getFinishConfirm: () => {
        const elapsed = this.engine.elapsed(Date.now());
        const dist = this.rec?.lastDist ?? 0;
        const sub = this.eq === 'treadmill' && dist > 16
          ? `${hms(elapsed)} · ${(dist / 1609.344).toFixed(2)} mi recorded. End now and go to summary?`
          : `${hms(elapsed)} recorded. End now and go to summary?`;
        return { title: 'Finish workout?', sub, okLabel: 'Finish' };
      },
      getMetaForFlush: () => {
        if (!this.rec || this.guest) return null;
        this.rec.meta.releasedGates = this.engine.exportReleased();
        if (!this.isFreeTread && this.p.segments.length) this.rec.meta.customSegments = this.p.segments;
        if (this.isFreeTread) this.rec.meta.freestyleState = this.freestyle;
        if (this.hrAuto && this.isHrAutoEligible()) {
          const cfg = this.hrAuto.config;
          this.rec.meta.hrAutoMeta = {
            enabled: cfg.enabled,
            minBpm: cfg.minBpm,
            maxBpm: cfg.maxBpm,
            minInclinePct: cfg.minInclinePct,
            maxInclinePct: cfg.maxInclinePct,
            liveInclinePct: this.hrAuto.status.commandedInclinePct,
            nudges: this.hrAuto.status.nudgeCount,
          };
        }
        return this.rec.meta;
      },
      onRenderPause: (now) => this.updatePauseModal(now),
    });
    on('metro', () => {
      audio.unlock();
      if (this.eq === 'treadmill') {
        updateSettings({ chime: !getSettings().chime });
        if (this.engine.state === 'running') this.syncNativeCardio(false);
      } else {
        updateSettings({ metroEnabled: !getSettings().metroEnabled });
      }
      this.loop();
    });
    this.root.querySelector('#barMore')?.addEventListener('click', () => this.openTargetsSheet());
    if (this.p.segments.length) {
      this.el.tl.addEventListener('click', () => this.openTargetsSheet());
      this.el.tl.addEventListener('keydown', (e) => {
        if ((e as KeyboardEvent).key === 'Enter' || (e as KeyboardEvent).key === ' ') {
          e.preventDefault();
          this.openTargetsSheet();
        }
      });
    }
    if (this.eq === 'treadmill') {
      this.el.tnAuto?.addEventListener('click', () => this.toggleAutoTread());
      this.el.tnHrAuto?.addEventListener('click', () => this.openHudHrSheet());
      this.root.querySelectorAll<HTMLElement>('[data-tspd]').forEach((b) =>
        this.wireHoldRepeat(b, () => this.adjustTreadSpeed(Number(b.dataset.tspd))));
      this.root.querySelectorAll<HTMLElement>('[data-tinc]').forEach((b) =>
        this.wireHoldRepeat(b, () => this.adjustTreadIncline(Number(b.dataset.tinc))));
      this.root.querySelectorAll<HTMLElement>('[data-ttime]').forEach((b) =>
        this.wireHoldRepeat(b, () => this.adjustTreadDuration(Number(b.dataset.ttime))));
      if (this.isFreeTread) {
        this.el.treadNext?.addEventListener('click', () => this.toggleFreestyle());
        this.el.tnInf?.addEventListener('click', () => this.toggleFreestyleOpenEnded());
      }
    }
    this.root.querySelectorAll<HTMLElement>('[data-trim]').forEach((b) =>
      b.addEventListener('click', () => {
        if (this.sessionTarget != null) this.setSessionTarget(this.sessionTarget + Number(b.dataset.trim));
      }));
    this.root.querySelector('#trimLbl')?.addEventListener('click', () => this.openTargetsSheet());
    this.root.querySelectorAll<HTMLElement>('[data-rep]').forEach((b) =>
      b.addEventListener('click', () => this.adjustSessionReps(Number(b.dataset.rep) as 1 | -1)));
    this.ratioBtns.forEach((b) =>
      b.addEventListener('click', () => {
        const r = b.dataset.ratio as GallowayRatio | undefined;
        if (r) this.setGallowayRatio(r);
      }));
    this.root.querySelectorAll<HTMLElement>('[data-lvl]').forEach((b) =>
      b.addEventListener('click', () => this.adjustManualLevel(Number(b.dataset.lvl))));
    this.root.querySelectorAll<HTMLElement>('[data-goal]').forEach((b) =>
      b.addEventListener('click', () => {
        if (this.engine.state !== 'ready' || !this.p.goal) return;
        const g = this.p.goal;
        this.goal = Math.min(g.max, Math.max(g.min, this.goal + Number(b.dataset.goal) * g.step));
        this.root.querySelector('#goalVal')!.textContent = String(this.goal);
      }));
  }

  // ------------------------------------------------------------------ actions

  private async hydrateResume(id: string): Promise<void> {
    const [meta, samples] = await Promise.all([getMeta(id), getSamples(id)]);
    if (this.dead || !meta || meta.status !== 'active' || this.engine.state !== 'ready') return;
    const s = getSettings();
    const targetSrc: RunSourceMode = meta.outdoor
      ? 'gps'
      : (meta.runSource ?? (s.runSource === 'gps' ? 'smart' : s.runSource));
    if (this.eq === 'treadmill' && s.runSource !== targetSrc) {
      this.lastRunSource = targetSrc;
      updateSettings({ runSource: targetSrc });
      this.syncTreadmillSourceMode();
    }
    if (meta.customSegments?.length && !this.isFreeTread) {
      this.p = { ...this.p, segments: meta.customSegments };
      this.engine.setProgram(this.p);
      const workSegs = meta.customSegments.filter((g) => (g.kind === 'work' || g.kind === 'steady') && !g.allOut);
      const refSeg = workSegs[workSegs.length - 1];
      if (refSeg?.mph != null) this.sessionTarget = refSeg.mph;
      else if (refSeg?.watts != null) this.sessionTarget = refSeg.watts;
      else if (refSeg?.rpm != null) this.sessionTarget = refSeg.rpm;
      this.rebuildTimelineDom();
    }
    if (this.isFreeTread && meta.freestyleState) {
      this.freestyle = meta.freestyleState;
      this.refreshFreestyleTimeline(true, samples.length);
    }
    if (this.hrAuto) {
      if (meta.hrAutoMeta) {
        const hm = meta.hrAutoMeta;
        this.hrAuto.hydrateRecovered({
          enabled: hm.enabled,
          minBpm: hm.minBpm,
          maxBpm: hm.maxBpm,
          minInclinePct: hm.minInclinePct,
          maxInclinePct: hm.maxInclinePct,
          liveInclinePct: hm.liveInclinePct,
          nudges: hm.nudges,
          elapsedSec: samples.length,
          nowMs: Date.now(),
        });
        this.hrAuto.updateConfig({ athleteHrMax: s.hrMax }, Date.now());
      } else {
        this.hrAuto.updateConfig({ enabled: false, athleteHrMax: s.hrMax }, Date.now());
      }
      this.lastHrStatus = this.hrAuto.status;
      this.hrUsedInSession = this.hrAuto.config.enabled;
    }
    this.rec = new Recorder(meta.id, meta.equipment, meta.programId, meta.name, meta.eventId, s.hrMax, { meta, samples }, meta.planSlot ?? null);
    if (this.eq === 'treadmill') {
      if (targetSrc === 'gps') {
        this.rec.meta.outdoor = true;
        this.rec.meta.runSource = 'gps';
        this.rec.gpsWeightKg = s.weightKg ?? 88.5;
        const seedDist = meta.distanceM ?? (samples.length ? samples[samples.length - 1].dist : 0);
        this.gps?.seed(seedDist);
        this.rec.gpsSource = (tNow) => this.gps?.track.sample(tNow) ?? null;
      } else if (targetSrc === 'manual') {
        this.rec.meta.runSource = 'manual';
        this.rec.manualPaceSource = (tSec) => this.resolveManualPace(tSec);
      } else {
        this.rec.meta.runSource = 'smart';
      }
    }
    this.attachRecorderSensors();
    this.engine.hydratePaused(samples.length, meta.releasedGates);
    this.guard.arm();
    this.el.go.textContent = 'PAUSED';
    this.el.go.classList.add('pause');
    this.root.querySelector('#goalCtl')?.setAttribute('hidden', '');
    this.pauseCtl?.open({ flush: false });
    this.loop();
  }

  private attachRecorderSensors(): void {
    this.offFrame?.();
    this.offRec?.();
    if (this.rec) {
      this.rec.onGapDetected = (gapStartMs) => {
        void this.drainNativeTelemetry(gapStartMs - 5000);
      };
    }
    this.offFrame = bikeFrame.on(() => { if (this.engine.state === 'running') this.rec?.onFrame(); });
    this.offRec = this.rec!.attach(() => {
      if (this.engine.state !== 'running') return null;
      const now = Date.now();
      const seg = this.engine.locate(now).seg;
      return { elapsed: this.engine.elapsed(now), targetRpm: seg?.rpm ?? (this.p.segments.length === 0 ? this.p.paceRpm ?? 0 : 0) };
    });
  }

  private drainNativeTelemetry(sinceMs?: number, timeoutMs = 1000): Promise<void> {
    if (!isNative() || this.guest || !this.rec) return Promise.resolve();
    if (this.drainingNativePromise) return this.drainingNativePromise;
    const rec = this.rec;
    let run!: Promise<void>;
    run = (async () => {
      try {
        const batch = await getNativeTelemetry(sinceMs ?? rec.meta.startEpochMs, timeoutMs);
        if (!batch || this.dead || !this.rec) return;
        mergeNativeHr(batch.hr);
        this.rec.applyNativeTelemetry(batch, getSettings().weightKg ?? 88.5);
      } finally {
        if (this.drainingNativePromise === run) this.drainingNativePromise = null;
      }
    })();
    this.drainingNativePromise = run;
    return run;
  }

  private adjustManualLevel(delta: number): void {
    const base = Math.max(3, live.tlvl >= 3 ? live.tlvl : live.lvl >= 3 ? Math.round(live.lvl) : this.manualLvl);
    this.manualLvl = Math.max(3, Math.min(80, Math.round(base + delta)));
    if (this.el.lvlLbl) this.el.lvlLbl.textContent = `GEAR LVL ${this.manualLvl}`;
    if (spinLink.connected) {
      void spinLink.command('SET_MODE:0').catch(() => {});
      void spinLink.command(`SET_LEVEL:${this.manualLvl}`).catch(() => {});
    }
  }

  private syncErg(running: boolean, seg: Segment | null): void {
    if (this.eq !== 'spin' || !spinLink.connected) return;
    // Native ForegroundService owns active Spin ERG transitions when the app is backgrounded.
    if (running && isNative() && this.nativeScheduleActive && !appForeground()) return;
    const now = Date.now();
    const desiredW = running && seg?.watts != null ? Math.max(50, Math.min(800, Math.round(seg.watts))) : null;
    const action = spinErgAction({
      desiredW,
      lastErgMode: this.lastErgMode,
      liveMode: live.mode,
      msSinceLastCmd: now - this.lastErgAt,
    });
    if (action === 'set_erg' && desiredW != null) {
      if (this.lastErgMode !== 1) {
        this.lastErgMode = 1;
        this.lastErgWatts = null;
        this.ergAcked = false;
        void spinLink.command('SET_MODE:1').catch(() => {});
      }
      if (this.lastErgWatts !== desiredW) {
        this.lastErgWatts = desiredW;
        this.lastErgAt = now;
        this.ergAcked = false;
        void spinLink.command(`SET_WATTS:${desiredW}`).catch(() => {});
      } else if (!this.ergAcked && live.mode === 1 && Math.abs(live.tgtW - desiredW) <= 1) {
        this.ergAcked = true;
      } else if (
        this.ergAcked &&
        live.mode === 1 &&
        live.tgtW >= 50 &&
        live.tgtW !== desiredW &&
        now - this.lastErgAt > 1500 &&
        this.sessionTarget != null
      ) {
        const delta = live.tgtW - desiredW;
        if (Math.abs(delta) <= 25) {
          this.lastErgWatts = live.tgtW;
          this.lastErgAt = now;
          this.setSessionTarget(this.sessionTarget + delta);
          return;
        }
      } else if (!this.ergAcked && now - this.lastErgAt > 3000 && (live.mode !== 1 || Math.abs(live.tgtW - desiredW) > 1)) {
        this.lastErgAt = now;
        if (live.mode !== 1) void spinLink.command('SET_MODE:1').catch(() => {});
        void spinLink.command(`SET_WATTS:${desiredW}`).catch(() => {});
      }
    } else if (action === 'release_erg') {
      this.releaseErg();
    } else if (action === 'clear_erg') {
      this.lastErgAt = now;
      void spinLink.command('SET_MODE:0').catch(() => {});
    }
  }

  private releaseErg(): void {
    if (this.eq !== 'spin') return;
    const hadErg = this.lastErgMode === 1;
    const staleErg = live.mode === 1;
    this.lastErgMode = 0;
    this.lastErgWatts = null;
    this.ergAcked = false;
    if ((!hadErg && !staleErg) || !spinLink.connected) return;
    void spinLink.command('SET_MODE:0').catch(() => {});
    if (hadErg) void spinLink.command('SET_LEVEL:5').catch(() => {});
  }

  private syncNativeCardio(includeWavs = false, now = Date.now()): void {
    if (!isNative()) return;
    if (this.engine.state !== 'running') {
      this.nativeScheduleActive = false;
      void workoutService.clearCardio();
      return;
    }
    const st = getSettings();
    const chimeVol = this.eq === 'treadmill' && this.runSource() === 'gps'
      ? Math.max(st.metroVolume, 0.9)
      : st.metroVolume;
    const elapsedSec = this.engine.elapsed(now);
    const treadTargetUrl = this.treadDeck?.activeBaseUrl() ?? '';
    if (this.isFreeTread) {
      if (this.freestyle.mode === 'rest' && this.freestyle.restCountdownSec != null) {
        const restSeg: Segment = {
          kind: 'rest',
          label: 'REST',
          tag: `REST ${Math.max(1, this.freestyle.restCount)}`,
          seconds: this.freestyle.restCountdownSec,
          rpm: null,
          mph: this.freestyle.restMph,
          incline: this.freestyle.restIncline,
        };
        const runSeg: Segment = {
          kind: 'work',
          label: 'RUN',
          tag: `RUN ${this.freestyle.runCount + 1}`,
          seconds: 3600,
          rpm: null,
          mph: this.freestyle.runMph,
          incline: this.freestyle.runIncline,
        };
        const intoRest = Math.max(0, elapsedSec - this.freestyle.blockStartSec);
        const schedule = buildNativeCardioSchedule({
          title: this.guest ? `Guest · ${this.p.name}` : this.p.name,
          program: this.p,
          segments: [restSeg, runSeg],
          elapsedSec: intoRest,
          equipment: this.eq,
          spinDeviceId: '',
          treadTargetUrl,
          sound: st.chime,
          volume: chimeVol,
          warnSec: 5,
          openGateIndex: -1,
        });
        if (schedule) {
          this.nativeScheduleActive = true;
          void workoutService.setCardio({
            scheduleJson: JSON.stringify(schedule),
            ...(includeWavs
              ? {
                  wavBase64: audio.getWavBase64('chime'),
                  downWavBase64: audio.getWavBase64('chimeDown'),
                  endWavBase64: audio.getWavBase64('end'),
                  warnWavBase64: audio.getWavBase64('warn'),
                }
              : {}),
          });
          return;
        }
      }
      this.nativeScheduleActive = false;
      void workoutService.clearCardio();
      return;
    }
    const segs = this.engine.segments(elapsedSec);
    const loc = this.engine.locate(now);
    const openGateIndex = this.engine.waitingOnGate(now) ? loc.index : -1;
    const spinId = this.eq === 'spin' ? (spinLink.deviceId ?? '') : '';
    this.lastSyncedSpinId = spinId;
    const schedule = buildNativeCardioSchedule({
      title: this.guest ? `Guest · ${this.p.name}` : this.p.name,
      program: this.p,
      segments: segs,
      elapsedSec,
      goalMinutes: this.p.goal?.type === 'time' ? this.goal : 0,
      equipment: this.eq,
      spinDeviceId: spinId,
      treadTargetUrl,
      sound: st.chime,
      volume: chimeVol,
      warnSec: 5,
      openGateIndex,
    });
    if (!schedule) {
      this.nativeScheduleActive = false;
      void workoutService.clearCardio();
      return;
    }
    this.nativeScheduleActive = true;
    void workoutService.setCardio({
      scheduleJson: JSON.stringify(schedule),
      ...(includeWavs
        ? {
            wavBase64: audio.getWavBase64('chime'),
            downWavBase64: audio.getWavBase64('chimeDown'),
            endWavBase64: audio.getWavBase64('end'),
            warnWavBase64: audio.getWavBase64('warn'),
          }
        : {}),
    });
  }

  private start(): void {
    audio.unlock();
    const s = getSettings();
    const src = this.runSource();
    audio.setVolume(this.eq === 'treadmill' && src === 'gps' ? Math.max(s.metroVolume, 0.9) : s.metroVolume);
    const slot = this.guest ? null : (this.planSlot ?? calendar.forEquipment(this.eq).find((i) => i.programId === this.p.id)?.planSlot ?? null);
    const id = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
    const recName = this.guest ? `Guest · ${this.p.intervalsName}` : this.p.intervalsName;
    this.rec = new Recorder(id, this.eq, this.p.id, recName, null, s.hrMax, undefined, slot, !this.guest);
    this.lastManualPushSec = -1;
    if (!this.isFreeTread && this.p.segments.length) {
      this.rec.meta.customSegments = this.p.segments;
    }
    if (this.eq === 'treadmill') {
      this.rec.meta.runSource = src;
      if (this.isFreeTread) {
        this.freestyle = {
          ...this.freestyle,
          blockStartSec: 0,
          runCount: this.freestyle.mode === 'run' ? 1 : 0,
          restCount: this.freestyle.mode === 'rest' ? 1 : 0,
          history: [],
        };
        this.freeWarnedBlockStart = -1;
        this.rec.meta.freestyleState = this.freestyle;
      }
      if (src === 'gps') {
        this.rec.meta.outdoor = true;
        this.rec.gpsWeightKg = s.weightKg ?? 88.5;
        this.rec.gpsSource = (tNow) => this.gps?.track.sample(tNow) ?? null;
        this.gps?.setActive(true);
      } else if (src === 'manual') {
        resetTreadmillOdometer();
        this.rec.manualPaceSource = (tSec) => this.resolveManualPace(tSec);
      }
    }
    if (!this.guest && (this.eq === 'treadmill' || this.p.segments.length)) {
      void putMeta(this.rec.meta);
    }
    this.attachRecorderSensors();
    const now = Date.now();
    this.engine.start(now);
    this.guard.arm();
    this.lastIndex = -2;
    this.lastBeaconTransitionAt = null;
    this.nativeHandledIndex = -1;
    this.nativeHandledComplete = false;
    this.preRampedIndex = -1;
    this.freePreRampedBlockStart = -1;
    this.speedDetachedByOverride = false;
    workoutKeepAlive.startWorkout('cardio', {
      title: this.guest ? `Guest · ${this.p.name}` : `Armory Fit · ${this.p.name}`,
      text: 'Starting…',
      startMs: now,
    });
    if (src === 'smart') this.treadLan?.start();
    if (this.hrAuto && this.isHrAutoEligible()) {
      const initInc = this.isFreeTread
        ? this.freestyle.runIncline
        : (this.p.segments.find((g) => g.kind === 'steady')?.incline ?? this.p.segments[0]?.incline ?? 0);
      this.hrAuto.updateConfig({ athleteHrMax: s.hrMax }, now);
      this.hrAuto.resetSession(initInc, bikeFresh() ? live.incline : 0, now);
      this.lastHrStatus = this.hrAuto.status;
      this.hrUsedInSession = this.hrAuto.config.enabled;
      this.syncHrAutoMeta();
    } else {
      this.hrUsedInSession = false;
    }
    this.treadDeck?.resetDedupe();
    this.pushAutoTreadTarget(this.currentTreadSegment(now), { immediate: true, force: true });
    this.syncNativeCardio(true, now);
    this.el.go.textContent = 'PAUSE';
    this.el.go.classList.add('pause');
    this.root.querySelector('#goalCtl')?.setAttribute('hidden', '');
  }

  private updatePauseModal(now: number): void {
    const elapsed = this.engine.elapsed(now);
    const loc = this.engine.locate(now);
    const freeTick = this.isFreeTread ? checkFreestyleTick(this.freestyle, elapsed) : null;
    const baseSeg = !this.isFreeTread && loc.index >= 0
      ? (this.baseProgram.segments[loc.index] ?? this.baseProgram.segments.find((g) => g.kind === loc.seg?.kind) ?? loc.seg)
      : null;
    const plan = computePauseModalPlan({
      isFreeTread: this.isFreeTread,
      freestyleMode: this.freestyle.mode,
      freestyleRestRemSec: freeTick?.remainingSec ?? null,
      seg: this.isFreeTread ? null : loc.seg,
      nextSeg: this.isFreeTread ? null : loc.next,
      intoSec: loc.into,
      remainingSec: loc.remaining,
      nominalSegSec: baseSeg?.seconds ?? loc.seg?.seconds ?? 0,
      isGalloway: isGallowayProgram(this.baseProgram),
      segments: this.p.segments,
      activeIndex: Math.max(0, loc.index),
    });
    this.pausePlan = plan;
    this.el.pauseSub.textContent = plan.blockSummary
      ? `${hms(elapsed)} elapsed · ${plan.blockSummary}`
      : `${hms(elapsed)} elapsed`;
    this.el.resume.textContent = plan.primaryLabel;
    this.el.resumeAlt.hidden = !plan.altAction;
    if (plan.altAction) this.el.resumeAlt.textContent = plan.altLabel;
  }

  private pause(): void {
    if (this.engine.state !== 'running') return;
    const now = Date.now();
    this.engine.pause(now);
    this.lastBeaconTransitionAt = null;
    this.preRampedIndex = -1;
    this.freePreRampedBlockStart = -1;
    audio.setMetronome(false, null);
    this.releaseErg();
    if (this.hrAuto) {
      this.hrAuto.onPause(now);
      this.lastHrStatus = this.hrAuto.status;
      this.syncHrAutoMeta();
    }
    this.releaseAutoTread();
    this.treadLan?.stop();
    this.gps?.setActive(false);
    this.nativeScheduleActive = false;
    void workoutService.clearCardio();
    this.pauseCtl?.open({ now });
    this.loop();
    workoutKeepAlive.updateWorkout('cardio', {
      title: `Armory Fit · ${this.p.name}`,
      text: `PAUSED · ${hms(this.engine.elapsed(now))}`,
    });
  }

  private resume(): void {
    this.pauseCtl?.close();
    this.pausePlan = null;
    const now = Date.now();
    this.engine.resume(now);
    workoutKeepAlive.startWorkout('cardio', {
      title: this.guest ? `Guest · ${this.p.name}` : `Armory Fit · ${this.p.name}`,
      text: 'Resumed…',
      startMs: Math.round(now - this.engine.elapsed(now) * 1000),
    });
    const src = this.runSource();
    if (src === 'smart') this.treadLan?.start();
    else if (src === 'gps') this.gps?.setActive(true);
    if (this.hrAuto && this.isHrAutoEligible()) {
      this.hrAuto.onResume(bikeFresh() ? live.incline : 0, now);
      this.lastHrStatus = this.hrAuto.status;
      this.syncHrAutoMeta();
    }
    if (this.hrAuto?.status.state !== 'manual_override') {
      this.treadDeck?.resetDedupe();
      this.pushAutoTreadTarget(this.currentTreadSegment(now), { immediate: true, force: true });
    }
    this.syncNativeCardio(true, now);
    this.loop();
  }

  private resumeWithAlt(): void {
    const plan = this.pausePlan;
    if (!plan?.altAction || this.engine.state !== 'paused') {
      this.resume();
      return;
    }
    const now = Date.now();
    if (plan.altAction === 'freestyle_run') {
      this.pauseCtl?.close();
      this.pausePlan = null;
      this.engine.resume(now);
      const src = this.runSource();
      if (src === 'smart') this.treadLan?.start();
      else if (src === 'gps') this.gps?.setActive(true);
      if (this.hrAuto && this.isHrAutoEligible()) {
        this.hrAuto.onResume(bikeFresh() ? live.incline : 0, now);
        this.lastHrStatus = this.hrAuto.status;
        this.syncHrAutoMeta();
      }
      workoutKeepAlive.startWorkout('cardio', {
        title: this.guest ? `Guest · ${this.p.name}` : `Armory Fit · ${this.p.name}`,
        text: 'Resumed…',
        startMs: Math.round(now - this.engine.elapsed(now) * 1000),
      });
      if (this.freestyle.mode === 'rest') this.toggleFreestyle();
      else {
        if (this.hrAuto?.status.state !== 'manual_override') {
          this.treadDeck?.resetDedupe();
          this.pushAutoTreadTarget(this.currentTreadSegment(now), { immediate: true, force: true });
        }
        this.syncNativeCardio(true, now);
        this.loop();
      }
      return;
    }
    if (plan.altAction === 'restart_work') {
      const loc = this.engine.locate(now);
      const res = restartPlannedActiveBlock(this.p.segments, Math.max(0, loc.index), loc.into, plan.nominalWorkSec);
      if (res.changed) {
        this.p = { ...this.p, segments: res.segments };
        this.engine.setProgram(this.p);
        if (this.rec && !this.guest) {
          this.rec.meta.customSegments = this.p.segments;
          void putMeta(this.rec.meta);
        }
        this.rebuildTimelineDom();
      }
      if (getSettings().haptics) buzz([40]);
      this.resume();
      return;
    }
    if (plan.altAction === 'skip_to_next') {
      this.pauseCtl?.close();
      this.pausePlan = null;
      this.engine.resume(now);
      if (this.engine.skip(now)) {
        this.lastIndex = this.engine.locate(now).index;
        this.lastBeaconTransitionAt = now;
        if (this.rec && !this.guest) {
          this.rec.meta.releasedGates = this.engine.exportReleased();
          void putMeta(this.rec.meta);
        }
        if (getSettings().haptics) buzz([60]);
      }
      workoutKeepAlive.startWorkout('cardio', {
        title: this.guest ? `Guest · ${this.p.name}` : `Armory Fit · ${this.p.name}`,
        text: 'Resumed…',
        startMs: Math.round(now - this.engine.elapsed(now) * 1000),
      });
      const src = this.runSource();
      if (src === 'smart') this.treadLan?.start();
      else if (src === 'gps') this.gps?.setActive(true);
      if (this.hrAuto && this.isHrAutoEligible()) {
        this.hrAuto.onResume(bikeFresh() ? live.incline : 0, now);
        this.lastHrStatus = this.hrAuto.status;
        this.syncHrAutoMeta();
      }
      this.treadDeck?.resetDedupe();
      this.pushAutoTreadTarget(this.currentTreadSegment(now), { immediate: true, force: true });
      this.syncNativeCardio(true, now);
      this.loop();
    }
  }

  private async finish(): Promise<void> {
    if (this.finishing) return;
    this.finishing = true;
    this.closeHrSheet?.();
    this.closeHrSheet = null;
    const now = Date.now();
    this.engine.finish(now);
    this.guard.disarm();
    if (this.rec) this.rec.tick(this.engine.elapsed(now), 0);
    await this.drainNativeTelemetry(this.rec?.meta.startEpochMs, 900);
    if (this.dead) return;
    this.offRec?.();
    this.offRec = null;
    audio.setMetronome(false, null);
    this.releaseErg();
    if (this.hrAuto) {
      this.hrAuto.onPause(now);
      this.lastHrStatus = this.hrAuto.status;
      this.syncHrAutoMeta();
    }
    this.releaseAutoTread();
    this.pauseCtl?.close();
    this.pauseCtl?.closeDone();
    this.treadLan?.stop();
    void this.gps?.stop();
    setRunGpsStatus('idle');
    this.nativeScheduleActive = false;
    void workoutService.clearCardio();
    this.wbActive = false;
    this.lastWbPushAt = 0;
    this.lastWbSig = '';
    setWallboardCardioState(null);
    workoutKeepAlive.endWorkout('cardio');
    await this.showSummary();
  }

  private async discardActive(): Promise<void> {
    if (this.timer) { clearInterval(this.timer); this.timer = null; }
    this.closeHrSheet?.();
    this.closeHrSheet = null;
    this.engine.finish(Date.now());
    this.guard.dispose();
    this.offRec?.();
    this.offRec = null;
    audio.setMetronome(false, null);
    this.releaseErg();
    this.hrAuto?.onPause(Date.now());
    this.releaseAutoTread();
    this.pauseCtl?.close();
    this.pauseCtl?.closeDone();
    this.treadLan?.stop();
    void this.gps?.stop();
    setRunGpsStatus('idle');
    this.nativeScheduleActive = false;
    void workoutService.clearCardio();
    this.wbActive = false;
    this.lastWbPushAt = 0;
    this.lastWbSig = '';
    setWallboardCardioState(null);
    workoutKeepAlive.endWorkout('cardio');
    if (this.rec) {
      if (!this.guest) await discard(this.rec.meta.id);
      this.rec = null;
    }
    allowNextRoute();
    location.hash = this.guest ? `#/${this.eq}` : '#/';
  }

  // ------------------------------------------------------------------ main loop (10 Hz)

  private loop(): void {
    if (this.dead || this.view !== 'hud') return;
    const now = Date.now();
    const st = getSettings();
    const running = this.engine.state === 'running';
    const effectiveMode: RecoveryMode = this.guest ? 'timed' : st.recoveryMode;
    this.engine.setRecoveryMode(effectiveMode);
    // HR-gated recovery: end the block when HR is back at the target (floor / ceiling rules in domain/gate.ts)
    const hrNow = hrFresh() ? live.hr : null;
    const hrLimit = recoveryLimitBpm(st.hrMax, st.recoveryHrPct);
    if (running) {
      const released = this.engine.checkGate(now, { hr: hrNow, hrLimit, mode: effectiveMode, lead: Math.max(RAMP_TRANSITION_SEC, st.metroLead ?? 3), debounceMs: 2500 });
      if (released !== null) {
        if (this.rec && !this.guest) {
          this.rec.meta.releasedGates = this.engine.exportReleased();
          void putMeta(this.rec.meta);
        }
        this.syncNativeCardio(false, now);
        if (st.haptics) buzz([80, 60, 80]);
      }
    }
    const elapsed = this.engine.elapsed(now);
    if (this.eq === 'treadmill' && this.runSource() === 'smart' && this.treadDeck && !this.treadDeck.online) {
      this.probeUpperMaster(false);
    }
    const loc = this.engine.locate(now);
    let freeTick = this.isFreeTread ? checkFreestyleTick(this.freestyle, elapsed) : null;
    if (this.isFreeTread && running && freeTick) {
      if (freeTick.warning5s && this.freeWarnedBlockStart !== this.freestyle.blockStartSec) {
        this.freeWarnedBlockStart = this.freestyle.blockStartSec;
        const inBackground = !appForeground();
        if (!isNative() || !this.nativeScheduleActive || !inBackground) {
          if (this.freestyle.mode === 'rest' && this.freestyle.restCountdownSec != null && shouldPreRampTreadmill({
            curMph: this.freestyle.restMph,
            nextMph: this.freestyle.runMph,
            curDurationSec: this.freestyle.restCountdownSec,
            remainingSec: freeTick.remainingSec ?? 5,
          })) {
            this.freePreRampedBlockStart = this.freestyle.blockStartSec;
            this.pushAutoTreadTarget(freestyleOppositeSegment(this.freestyle), { immediate: true, force: true });
          }
          if (st.chime) audio.warn();
          if (st.haptics) buzz([60, 40, 60]);
        }
      }
      if (freeTick.expired) {
        const wasPreRamped = this.freePreRampedBlockStart === this.freestyle.blockStartSec;
        this.freestyle = toggleFreestyleMode(this.freestyle, elapsed, true);
        this.freeWarnedBlockStart = -1;
        this.freePreRampedBlockStart = -1;
        this.lockSince = null;
        this.lastBeaconTransitionAt = now;
        if (this.rec && !this.guest) {
          this.rec.meta.freestyleState = this.freestyle;
          void putMeta(this.rec.meta);
        }
        const suppress = shouldSuppressLateJsChime({
          isNative: isNative(),
          hidden: !appForeground(),
          nativeScheduleActive: this.nativeScheduleActive,
          locIndex: 1,
          locIntoSec: 0,
          nativeHandledIndex: this.nativeHandledIndex,
        });
        this.nativeHandledIndex = -1;
        this.syncNativeCardio(false, now);
        if (!suppress) {
          if (!wasPreRamped) {
            this.pushAutoTreadTarget(freestyleCurrentSegment(this.freestyle, elapsed, false), { immediate: true, force: true });
          }
          const isEaseDown = this.freestyle.mode === 'rest';
          if (st.chime) {
            if (isEaseDown) audio.chimeDown();
            else audio.chime();
          }
          if (st.haptics) buzz(isEaseDown ? [120, 70, 120] : [220, 80, 220]);
        }
        this.refreshFreestyleTimeline(true, elapsed);
        freeTick = checkFreestyleTick(this.freestyle, elapsed);
      }
    }
    const freeSeg = this.isFreeTread ? freestyleCurrentSegment(this.freestyle, elapsed, !this.active) : null;
    const freeNext = this.isFreeTread ? freestyleOppositeSegment(this.freestyle) : null;
    const seg = this.isFreeTread ? freeSeg : loc.seg;
    const nextSeg = this.isFreeTread ? freeNext : loc.next;
    const waiting = !this.isFreeTread && !!seg?.gate && this.engine.waitingOnGate(now);
    this.gateState = !this.isFreeTread && seg?.gate
      ? { waiting, timerOnly: effectiveMode === 'timed' || hrNow == null, into: loc.into, minSec: seg.gate.minSec, nominal: this.p.segments[loc.index]?.seconds ?? seg.seconds, hrLimit }
      : null;
    const targetRpm = seg?.rpm ?? (this.p.segments.length === 0 ? this.p.paceRpm ?? 0 : 0);

    const src = this.runSource();
    if (this.eq === 'treadmill' && src === 'manual' && running) {
      const secInt = Math.floor(elapsed);
      if (secInt !== this.lastManualPushSec) {
        this.lastManualPushSec = secInt;
        pushTreadmill(this.resolveManualPace(secInt), now, 'manual');
      }
    }

    this.syncErg(running, seg);
    if (running) this.rec?.tick(elapsed, targetRpm);

    // Planned treadmill 5s pre-ramp on upward speed transitions ONLY (REST/WALK -> JOG)
    if (!this.isFreeTread && running && this.eq === 'treadmill' && loc.seg && loc.next && this.isAutoTreadActive()) {
      const nextIdx = loc.index + 1;
      const bgOwned = isNative() && this.nativeScheduleActive && !appForeground();
      const waitingOnHrNow = !!this.gateState?.waiting && !this.gateState.timerOnly;
      const curDurSec = this.p.segments[loc.index]?.seconds ?? loc.seg.seconds;
      if (!bgOwned && this.preRampedIndex !== nextIdx && shouldPreRampTreadmill({
        curMph: loc.seg.mph,
        nextMph: loc.next.mph,
        curDurationSec: curDurSec,
        remainingSec: loc.remaining,
        waitingOnHr: waitingOnHrNow,
      })) {
        this.preRampedIndex = nextIdx;
        this.pushAutoTreadTarget(loc.next, { immediate: true, force: true });
      }
    }

    // transitions
    if (!this.isFreeTread && running && loc.index !== this.lastIndex) {
      if (this.lastIndex >= 0 && this.p.segments.length) {
        this.lastBeaconTransitionAt = now;
        const alreadyPreRamped = this.preRampedIndex === loc.index;
        if (alreadyPreRamped) this.preRampedIndex = -1;
        const suppress = shouldSuppressLateJsChime({
          isNative: isNative(),
          hidden: !appForeground(),
          nativeScheduleActive: this.nativeScheduleActive,
          locIndex: loc.index,
          locIntoSec: loc.into,
          nativeHandledIndex: this.nativeHandledIndex,
        });
        if (!suppress) {
          if (!alreadyPreRamped) {
            this.pushAutoTreadTarget(loc.seg, { immediate: true, force: true });
          }
          const isEaseDown = loc.seg?.kind === 'rest' || loc.seg?.kind === 'float' || loc.seg?.kind === 'cooldown';
          if (st.chime) {
            if (isEaseDown) audio.chimeDown();
            else audio.chime();
          }
          if (st.haptics) buzz(isEaseDown ? [120, 70, 120] : [220, 80, 220]);
        }
        if (loc.seg?.incline != null && this.hrAuto && this.isHrAutoEligible()) {
          this.hrAuto.notifyCommandedIncline(loc.seg.incline, bikeFresh() ? live.incline : 0, now, {
            trackUsage: loc.seg.kind === 'steady',
            resetUsageIfIdle: loc.seg.kind === 'steady',
          });
          this.lastHrStatus = this.hrAuto.status;
        }
      }
      this.lastIndex = loc.index;
      this.lockSince = null;
    }

    // 3 s smoothed readings drive the numbers, the cue text and the lock-in test
    const isTread = this.eq === 'treadmill';
    const gpsSample = isTread && src === 'gps' ? (this.gps?.track.sample(now) ?? null) : null;
    const gpsFresh = !!(gpsSample && gpsSample.fresh);
    const manualPace = isTread && src === 'manual' ? this.resolveManualPace(Math.floor(elapsed)) : null;
    const bike = isTread
      ? (src === 'manual' ? true : src === 'gps' ? gpsFresh : bikeFresh())
      : bikeFresh();
    const cadS = bike ? this.cadAvg.value(now) ?? 0 : 0;
    const wS = bike ? this.wAvg.value(now) ?? 0 : 0;
    const mphS = isTread && src === 'manual'
      ? (manualPace!.spdKmh / 1.609344)
      : isTread && src === 'gps'
        ? (gpsFresh ? gpsSample!.speedMs * 2.236936 : 0)
        : (bike ? this.spdAvg.value(now) ?? 0 : 0);
    // bar needle + cue use their own (shorter) window so they agree with each other
    const needleMs = Number(st.needleSmooth) * 1000;
    const cadN = !bike ? 0 : needleMs <= 0 ? live.cad : this.cadAvg.value(now, needleMs) ?? 0;
    const wN = !bike ? 0 : needleMs <= 0 ? live.w : this.wAvg.value(now, needleMs) ?? 0;
    const mphN = isTread && src === 'manual'
      ? mphS
      : isTread && src === 'gps'
        ? mphS
        : (!bike ? 0 : needleMs <= 0 ? (live.spd / 1.609344) : this.spdAvg.value(now, needleMs) ?? 0);

    // Smart Treadmill: shared belt-start auto-retry + HR Auto-Incline (eligible programs only)
    if (isTread && src === 'smart' && this.treadDeck) {
      const liveMphRaw = bike ? (live.spd / 1.609344) : 0;
      const liveIncRaw = bike ? live.incline : 0;
      const beltMoving = bike && liveMphRaw >= 0.45;
      this.treadDeck.tickBeltStart(beltMoving, running, now, (applied) => {
        if (applied.incline != null && this.hrAuto && this.isHrAutoEligible()) {
          const curSeg = this.currentTreadSegment(Date.now());
          const isHrPhase = this.isFreeTread ? this.freestyle.mode === 'run' : curSeg?.kind === 'steady';
          this.hrAuto.notifyCommandedIncline(applied.incline, liveIncRaw, Date.now(), {
            trackUsage: isHrPhase,
            resetUsageIfIdle: isHrPhase,
          });
        }
      });
      if (this.hrAuto && this.isHrAutoEligible()) {
        const phaseEligible = this.isFreeTread
          ? this.freestyle.mode === 'run'
          : seg?.kind === 'steady';
        const standbyLabel = !running
          ? (this.engine.state === 'paused' ? 'PAUSED' : 'READY')
          : this.isFreeTread
            ? 'REST'
            : (seg?.label || 'HOLD');
        const hrRes = this.hrAuto.tick({
          nowMs: now,
          running,
          phaseEligible,
          standbyLabel,
          autoTreadOnline: this.isAutoTreadActive(),
          targetPending: this.treadDeck.hasPendingTarget(),
          bikeFresh: bike,
          liveMph: liveMphRaw,
          liveInclinePct: liveIncRaw,
          hrBpm: hrNow ?? 0,
          hrFresh: hrFresh(now),
        });
        this.lastHrStatus = hrRes.status;
        if (hrRes.status.active) this.hrUsedInSession = true;
        if (hrRes.action.type === 'nudge') {
          const nextInc = hrRes.action.nextInclinePct;
          const delta = hrRes.action.deltaPct;
          void this.treadDeck.applyTarget(null, nextInc, {
            immediate: true,
            force: true,
            running: true,
            beltMoving,
            retryOnBeltStart: false,
          }).then((ok) => {
            if (this.dead || !this.hrAuto) return;
            const tDone = Date.now();
            if (ok) {
              const curNow = this.currentTreadSegment(tDone);
              const phaseOkNow = this.isFreeTread ? this.freestyle.mode === 'run' : curNow?.kind === 'steady';
              const stillEligible = this.engine.state === 'running'
                && this.hrAuto.config.enabled
                && this.hrAuto.status.state !== 'manual_override'
                && phaseOkNow;
              if (!stillEligible) {
                this.hrAuto.revertNudgeFailed(tDone);
                this.lastHrStatus = this.hrAuto.status;
                if (this.engine.state === 'running' && !phaseOkNow && curNow) {
                  this.pushAutoTreadTarget(curNow, { immediate: true, force: true });
                }
                return;
              }
              this.hrAuto.confirmNudgeApplied(nextInc, tDone);
              this.lastHrStatus = this.hrAuto.status;
              this.applyHudLiveIncline(nextInc, tDone);
              toast(`HR Auto ${delta > 0 ? '↑' : '↓'} ${nextInc.toFixed(1)}% grade`);
            } else {
              this.hrAuto.revertNudgeFailed(tDone);
              this.lastHrStatus = this.hrAuto.status;
            }
          });
        } else if (hrRes.action.type === 'console_override') {
          const phys = hrRes.action.physicalInclinePct;
          this.releaseAutoTread();
          this.applyHudLiveIncline(phys, now);
          toast(`Console incline changed to ${phys.toFixed(1)}% — HR Auto paused`);
        } else if (hrRes.action.type === 'belt_restart_resync' && !this.treadDeck.hasPendingTarget()) {
          this.treadDeck.resetDedupe();
          this.pushAutoTreadTarget(this.currentTreadSegment(now), { immediate: true, force: true });
        }
      }
    }

    const isErgSeg = seg?.watts != null;
    const isTreadSeg = seg?.mph != null;
    if (running && seg && !seg.allOut) {
      const onTarget = isTreadSeg
        ? Math.abs(mphS - seg.mph!) <= CORRIDOR_MPH
        : isErgSeg
          ? (cadS >= 65 && Math.abs(wS - seg.watts!) <= CORRIDOR_WATTS)
          : (seg.rpm != null && Math.abs(cadS - seg.rpm) <= CORRIDOR_RPM);
      if (onTarget) this.lockSince ??= now;
      else this.lockSince = null;
    } else {
      this.lockSince = null;
    }
    const lockedIn = this.lockSince != null && now - this.lockSince >= 3000;

    // metronome (cycling only; treadmill uses transition chimes)
    const cfg: PacerConfig = { mode: st.metroMode, lead: st.metroLead, tail: st.metroTail, autoMute: st.metroAutoMute };
    const dec = pacerDecision(this.p, loc, cfg, st.metroEnabled, lockedIn);
    audio.setMetronome(this.eq !== 'treadmill' && running && dec.play, dec.bpm);

    // 5 s red ramp-up transition window (only when stepping UP into higher intensity, never when leaving work)
    const gs = this.gateState;
    let shownLeft = this.isFreeTread
      ? (freeTick?.remainingSec ?? 9999)
      : loc.remaining;
    if (gs?.waiting) {
      shownLeft = gs.timerOnly ? Math.max(0, gs.nominal - gs.into) : Math.max(0, gs.minSec - gs.into);
    }
    const waitingOnHr = !!gs?.waiting && !gs.timerOnly;
    const inRampTransition = running && !waitingOnHr && nextSeg !== null
      && shownLeft <= RAMP_TRANSITION_SEC && isRampUpTransition(seg, nextSeg);

    // cue + overshoot chirp (smoothed, so a single hard pedal stroke doesn't nag)
    let cue: Cue = !running
      ? { level: 'idle', text: '', chirp: false }
      : (isTread && src === 'manual')
        ? { level: 'ok', text: 'PRESCRIBED PACE', chirp: false }
      : inRampTransition
        ? (nextSeg?.mph != null
            ? rampSpeedCueFor(seg, nextSeg, mphN)
            : nextSeg?.watts != null
              ? rampWattsCueFor(seg, nextSeg, wN, cadS)
              : rampCueFor(seg, nextSeg, cadN))
        : (isTreadSeg
            ? speedCueFor(seg, mphN)
            : isErgSeg
              ? wattsCueFor(seg, wN, cadS, loc.into)
              : cueFor(seg, cadN, loc.into));
    if (running && !inRampTransition && cue.level !== 'bad') {
      const gateLimit = waiting && !this.gateState?.timerOnly ? hrLimit : null;
      const extra = hrCue(seg, hrNow ?? 0, st.hrMax, gateLimit);
      if (extra) cue = { ...extra, chirp: cue.chirp };
    }
    if (cue.chirp && now - this.lastChirp > 6000) {
      this.lastChirp = now;
      audio.chirp();
      if (st.haptics) buzz([120, 60, 120]);
    }

    // goal / completion
    if (running && !this.completeShown) {
      const done = (this.p.segments.length && loc.complete)
        || (this.p.goal?.type === 'time' && elapsed >= this.goal * 60)
        || (this.p.goal?.type === 'cal' && (this.rec?.lastKcal ?? 0) >= this.goal);
      if (done) {
        this.completeShown = true;
        this.engine.pause(now);
        audio.setMetronome(false, null);
        this.releaseAutoTread();
        this.treadLan?.stop();
        this.gps?.setActive(false);
        const inBackground = !appForeground();
        if (!isNative() || (!this.nativeHandledComplete && !inBackground)) {
          audio.end();
          if (st.haptics) buzz([300, 100, 300, 100, 300]);
        }
        this.nativeScheduleActive = false;
        void workoutService.clearCardio();
        this.pauseCtl?.openDone();
      }
    }

    // lock-screen notification text (Android app only), every 5 s
    if (running && now - this.lastSvc > 5000) {
      this.lastSvc = now;
      const hr = hrFresh() ? live.hr : 0;
      const incNow = src === 'manual' ? this.resolveManualPace(Math.floor(elapsed)).inclinePct : live.incline;
      const hrAutoTag = this.isHrAutoEligible() && this.lastHrStatus?.active ? ` · ${this.lastHrStatus.pillText}` : '';
      const svcBody = this.eq === 'treadmill'
        ? (src === 'gps'
            ? `${mmss(elapsed)} · ${((this.rec?.lastDist ?? 0) / 1609.344).toFixed(2)} mi · ${mphS.toFixed(1)} mph · ${hr || '--'} BPM`
            : `${mmss(elapsed)} · ${mphS.toFixed(1)} mph · ${incNow.toFixed(1)}% · ${hr || '--'} BPM${hrAutoTag}`)
        : `${mmss(elapsed)} · ${Math.round(wS)} W · ${hr || '--'} BPM`;
      workoutKeepAlive.updateWorkout('cardio', { title: `Armory Fit · ${this.p.name}`, text: svcBody });
    }

    this.paint(
      seg, nextSeg, this.isFreeTread ? (freeTick?.intoSec ?? 0) : loc.into, shownLeft,
      this.isFreeTread ? Math.max(0, this.freestyle.history.length) : loc.index, loc.complete, elapsed,
      cue, inRampTransition, dec.bpm, dec.play, running, cadS, wS, cadN, wN, mphS, mphN,
    );
  }

  // ------------------------------------------------------------------ painting

  private paint(
    seg: Segment | null, next: Segment | null, into: number, remaining: number, index: number, complete: boolean,
    elapsed: number, cue: Cue, inRampTransition: boolean, bpm: number | null, playing: boolean, running: boolean,
    cadS: number, wS: number, cadN: number, wN: number, mphS: number, mphN: number,
  ): void {
    const e = this.el;
    const p = this.p;
    const st = getSettings();
    const ready = this.engine.state === 'ready';
    const hr = hrFresh() ? live.hr : 0;
    const isTread = this.eq === 'treadmill';
    const src = this.runSource();
    const gpsSample = isTread && src === 'gps' ? (this.gps?.track.sample(Date.now()) ?? null) : null;
    const manualPace = isTread && src === 'manual' ? this.resolveManualPace(Math.floor(elapsed)) : null;
    const bike = isTread
      ? (src === 'manual' ? true : src === 'gps' ? !!(gpsSample && gpsSample.fresh) : bikeFresh())
      : bikeFresh();
    const isTreadCockpit = isTread;
    const isTreadFree = this.isFreeTread;

    // banner
    const shown = isTreadFree ? seg : (ready ? p.segments[0] ?? null : seg);
    const color = shown ? PHASE_COLOR[shown.kind] : '#1e9bff';
    e.banner.style.setProperty('--ph', color);
    e.ph.textContent = isTreadFree
      ? (this.engine.state === 'paused' ? `PAUSED · ${shown?.label ?? 'RUN'}` : (shown?.label ?? 'RUN'))
      : ready
        ? (isTreadCockpit && shown ? `READY · ${shown.label}` : 'READY')
        : this.engine.state === 'paused' ? 'PAUSED' : shown?.label ?? (p.goal ? 'GOAL' : isTread ? 'FREE RUN' : 'FREE RIDE');
    e.tag.textContent = shown?.tag ?? '';
    const targetText = shown ? segTarget(shown) : p.goal ? 'steady effort' : '';
    if (e.tgt) e.tgt.textContent = targetText;

    // countdown (whole seconds only)
    const gs = this.gateState;
    let shownLeft = remaining;
    if (gs?.waiting) {
      if (gs.timerOnly) shownLeft = Math.max(0, gs.nominal - gs.into);
      else shownLeft = Math.max(0, gs.minSec - gs.into);
    }
    const hrWait = !!gs?.waiting && !gs.timerOnly && gs.into >= gs.minSec;
    const waitingOnHr = !!gs?.waiting && !gs.timerOnly;
    if (isTreadCockpit) {
      const ft = isTreadFree ? checkFreestyleTick(this.freestyle, elapsed) : null;
      const isFreeRestTimed = isTreadFree && this.freestyle.mode === 'rest' && this.freestyle.restCountdownSec != null;
      const freeShownLeft = isFreeRestTimed
        ? (ready ? this.freestyle.restCountdownSec! : ft!.remainingSec!)
        : 9999;
      const effShownLeft = isTreadFree ? freeShownLeft : shownLeft;
      const segSeconds = isTreadFree
        ? (isFreeRestTimed ? this.freestyle.restCountdownSec! : Math.max(1, into))
        : (shown ? (this.p.segments[ready ? 0 : index]?.seconds ?? shown.seconds) : 1);

      if (isTreadFree) {
        const isRestMode = this.freestyle.mode === 'rest';
        e.tnClockCtl.classList.toggle('open-clock', !isRestMode);
        if (!isRestMode) {
          e.cdLabel.textContent = '';
          e.cdLabel.classList.remove('cd-tot');
          e.cd.textContent = ready ? '0:00' : mmss(Math.floor(into));
          e.cd.classList.remove('hot');
          (e.tnTimeDec as HTMLButtonElement).disabled = true;
          (e.tnTimeInc as HTMLButtonElement).disabled = true;
        } else if (isFreeRestTimed) {
          e.cdLabel.textContent = `/ ${mmss(this.freestyle.restCountdownSec!)}`;
          e.cdLabel.classList.add('cd-tot');
          e.cd.textContent = mmss(Math.ceil(freeShownLeft));
          e.cd.classList.toggle('hot', !ready && running && freeShownLeft <= 5);
          const minRest = ready ? TREAD_REST_TIME_MIN : Math.max(TREAD_REST_TIME_MIN, Math.ceil(into) + 5);
          (e.tnTimeDec as HTMLButtonElement).disabled = this.freestyle.restCountdownSec! <= minRest;
          (e.tnTimeInc as HTMLButtonElement).disabled = false;
          e.tnInf?.classList.remove('on');
        } else {
          e.cdLabel.textContent = 'OPEN REST';
          e.cdLabel.classList.remove('cd-tot');
          e.cd.textContent = ready ? '0:00' : mmss(Math.floor(into));
          e.cd.classList.remove('hot');
          (e.tnTimeDec as HTMLButtonElement).disabled = false;
          (e.tnTimeInc as HTMLButtonElement).disabled = false;
          e.tnInf?.classList.add('on');
        }
      } else {
        const showTot = !hrWait && !waitingOnHr;
        e.cdLabel.textContent = hrWait ? `HR ≤ ${gs!.hrLimit}` : waitingOnHr ? 'MIN REST' : `/ ${mmss(segSeconds)}`;
        e.cdLabel.classList.toggle('cd-tot', showTot);
        e.cd.textContent = ready ? mmss(p.segments[0].seconds) : hrWait ? `+${mmss(Math.floor(gs!.into - gs!.minSec))}` : mmss(Math.ceil(shownLeft));
        e.cd.classList.toggle('hot', !ready && shownLeft <= 5 && running && !hrWait && !waitingOnHr);
        const minDur = ready ? TREAD_PLANNED_TIME_MIN : Math.max(TREAD_PLANNED_TIME_MIN, Math.ceil(into) + 5);
        (e.tnTimeDec as HTMLButtonElement).disabled = segSeconds <= minDur;
        (e.tnTimeInc as HTMLButtonElement).disabled = false;
      }

      const treadModel = computeTreadHudModel({
        shown,
        next: isTreadFree ? next : (ready ? (p.segments[1] ?? null) : next),
        ready,
        running,
        paused: this.engine.state === 'paused',
        waitingOnHr,
        hrWait,
        into: ready ? 0 : into,
        shownLeft: effShownLeft,
        segSeconds,
        mph: mphS,
        liveIncline: src === 'manual' ? manualPace!.inclinePct : (bike ? live.incline : 0),
        bikeFresh: bike,
        runSource: src,
      });
      e.tnStatus.textContent = treadModel.statusText;
      e.tnStatus.dataset.level = treadModel.statusLevel;
      e.tnMph.textContent = treadModel.mphText;
      e.tnPace.textContent = treadModel.paceText;
      e.tnPace.hidden = !treadModel.paceText;
      e.tnGradeWrap.hidden = src === 'gps';
      const gradeVal = shown?.incline ?? 0;
      const hrActiveNow = this.isHrAutoEligible() && this.lastHrStatus?.active === true;
      e.tnGrade.textContent = `${gradeVal.toFixed(1)}%`;
      e.tnGradeWrap.classList.toggle('ok', treadModel.gradeState === 'ok');
      e.tnGradeWrap.classList.toggle('warn', !hrActiveNow && treadModel.gradeState === 'warn');
      this.paintAutoTreadPill();
      paintHrAutoBar(e.tnHrAuto, this.lastHrStatus, this.isHrAutoEligible());
      e.tnProgFill.style.width = isTreadFree && (!isFreeRestTimed || ready)
        ? (ready ? '0.0%' : '100.0%')
        : `${treadModel.blockProgressPct.toFixed(1)}%`;

      e.treadNext.style.setProperty('--nph', treadModel.nextColor);
      e.treadNext.dataset.stage = treadModel.nextStage;
      if (treadModel.nextDir) e.treadNext.dataset.dir = treadModel.nextDir;
      else delete e.treadNext.dataset.dir;
      if (isTreadFree) {
        const oppIsRest = this.freestyle.mode === 'run';
        e.txKicker.textContent = !oppIsRest && isFreeRestTimed && !ready && freeShownLeft <= 5
          ? `RUN IN ${Math.ceil(freeShownLeft)}s`
          : oppIsRest ? 'TAP FOR REST' : 'TAP TO RUN';
        e.txPhase.textContent = oppIsRest
          ? (this.freestyle.restOpenEnded ? 'REST · ∞' : `REST · ${fmtDur(this.freestyle.restTimerSec)}`)
          : 'RESUME RUN';
        const oppMph = oppIsRest ? this.freestyle.restMph : this.freestyle.runMph;
        const oppInc = oppIsRest ? this.freestyle.restIncline : this.freestyle.runIncline;
        e.txMeta.textContent = `${fmtPace(3600 / oppMph)} /mi${src !== 'gps' ? ` · ${oppInc.toFixed(1)}% GRADE` : ''}`;
        e.txMeta.classList.remove('grade-chg');
      } else {
        e.txKicker.textContent = treadModel.nextKicker;
        e.txPhase.textContent = treadModel.nextLabel;
        e.txMeta.textContent = treadModel.nextMetaText;
        e.txMeta.classList.toggle('grade-chg', treadModel.nextGradeChanged);
      }
      e.txRight.hidden = !treadModel.nextMphText;
      e.txArrow.textContent = treadModel.nextDir === 'up' ? '↑' : treadModel.nextDir === 'down' ? '↓' : '';
      e.txMph.textContent = treadModel.nextMphText;
    } else if (p.segments.length) {
      e.cdLabel.textContent = hrWait ? `RECOVER TO HR ≤ ${gs!.hrLimit}` : waitingOnHr ? 'MINIMUM REST' : next ? 'NEXT TRANSITION' : 'WORKOUT ENDS IN';
      e.cd.textContent = ready ? mmss(p.segments[0].seconds) : hrWait ? `+${mmss(Math.floor(gs!.into - gs!.minSec))}` : mmss(Math.ceil(shownLeft));
      e.cd.classList.toggle('hot', !ready && shownLeft <= 5 && running && !hrWait && !waitingOnHr);
      e.next.classList.toggle('soon', !ready && running && !waitingOnHr && shownLeft <= 5 && !!next);
      e.next.innerHTML = ready
        ? `FIRST UP: ${esc(p.segments[0].label)}`
        : next
          ? `NEXT: <b>${esc(next.label)}</b>${next.watts != null ? ` · ${Math.round(next.watts)} W` : next.rpm != null ? ` · ${rpmTxt(next)} RPM${next.allOut ? '' : ` · ${targetWatts(next)} W`}` : ' · full rest'}`
          : 'LAST BLOCK';
    } else if (p.goal?.type === 'time') {
      e.cd.textContent = mmss(Math.ceil(Math.max(0, this.goal * 60 - elapsed)));
      e.next.innerHTML = '&nbsp;';
      e.next.classList.remove('soon');
    } else if (p.goal?.type === 'cal') {
      e.cd.textContent = String(Math.ceil(Math.max(0, this.goal - (this.rec?.lastKcal ?? 0))));
      e.next.innerHTML = '&nbsp;';
      e.next.classList.remove('soon');
    } else {
      e.cd.textContent = mmss(elapsed);
      e.next.innerHTML = '&nbsp;';
      e.next.classList.remove('soon');
    }

    // transition light bar (5+5 symmetric top bar + full-screen peripheral wash)
    const beaconRem = isTreadFree
      ? (this.freestyle.mode === 'rest' && this.freestyle.restCountdownSec != null
          ? (ready ? this.freestyle.restCountdownSec : (checkFreestyleTick(this.freestyle, elapsed).remainingSec ?? Infinity))
          : Infinity)
      : (p.segments.length ? shownLeft : Infinity);
    const beaconNext = isTreadFree
      ? (this.freestyle.mode === 'rest' && this.freestyle.restCountdownSec != null ? next : null)
      : (ready ? (p.segments[1] ?? null) : next);
    const transitionAgeSec = this.lastBeaconTransitionAt != null
      ? Math.max(0, (Date.now() - this.lastBeaconTransitionAt) / 1000)
      : null;
    const beacon = computeTransitionBeacon({
      running,
      ready,
      paused: this.engine.state === 'paused',
      shown,
      next: beaconNext,
      remainingSec: beaconRem,
      waitingOnHr,
      transitionAgeSec,
    });
    const urgentAttr = beacon.urgent ? '1' : '0';
    if (e.hudBeacon.dataset.stage !== beacon.stage) e.hudBeacon.dataset.stage = beacon.stage;
    if (e.hudBeacon.dataset.tone !== beacon.tone) e.hudBeacon.dataset.tone = beacon.tone;
    if (e.hudBeacon.dataset.urgent !== urgentAttr) e.hudBeacon.dataset.urgent = urgentAttr;
    if (e.hudWash.dataset.stage !== beacon.stage) e.hudWash.dataset.stage = beacon.stage;
    if (e.hudWash.dataset.tone !== beacon.tone) e.hudWash.dataset.tone = beacon.tone;
    if (e.hudWash.dataset.urgent !== urgentAttr) e.hudWash.dataset.urgent = urgentAttr;
    for (const cell of this.beaconCells) {
      const idx = Number(cell.dataset.idx);
      cell.classList.toggle('lit', idx < beacon.litPerSide);
    }

    // timeline (compute headPct once and reuse for Wallboard; uses cached track geometry to avoid 10 Hz forced reflow)
    let headPct = 0;
    if (p.segments.length) {
      const total = totalSeconds(p);
      headPct = this.timelineHeadPct(index, seg, into, complete, ready, total);
      (e.tlHead as HTMLElement).style.left = `${headPct}%`;
      if (index !== this.tlIndex || ready !== this.tlReady) {
        this.tlIndex = index;
        this.tlReady = ready;
        this.tlSegEls.forEach((s, i) => {
          s.classList.toggle('past', !ready && i < index);
          s.classList.toggle('cur', !ready && i === index);
        });
      }
      e.ovRight.textContent = isTread
        ? `${Math.round(this.rec?.lastKcal ?? 0)} kcal`
        : `${mmss(elapsed)} / ${mmss(total)}`;
    } else if (isTreadFree) {
      this.refreshFreestyleTimeline(false, elapsed);
      headPct = this.freestyleHeadPct(elapsed, ready);
      (e.tlHead as HTMLElement).style.left = `${headPct}%`;
      e.ovRight.textContent = `${Math.round(this.rec?.lastKcal ?? 0)} kcal`;
    } else if (p.goal?.type === 'time') {
      (e.tlFill as HTMLElement).style.width = `${Math.min(100, (elapsed / (this.goal * 60)) * 100)}%`;
      e.ovRight.textContent = `${mmss(elapsed)} / ${mmss(this.goal * 60)}`;
    } else if (p.goal?.type === 'cal') {
      (e.tlFill as HTMLElement).style.width = `${Math.min(100, ((this.rec?.lastKcal ?? 0) / this.goal) * 100)}%`;
      e.ovRight.textContent = `${Math.round(this.rec?.lastKcal ?? 0)} / ${this.goal} cal`;
    } else {
      e.ovRight.textContent = mmss(elapsed);
    }

    // cue + center bar (the bar uses the Settings → cadence bar smoothing window, default 2 s)
    const gaugeModel = computeGaugeModel(shown, next, cadN, wN, inRampTransition, mphN);
    if (!isTreadCockpit && e.cue && e.gauge) {
      e.cue.textContent = cue.text || '\u00a0';
      e.cue.className = `cue ${cue.level}`;
      this.paintGaugeModel(gaugeModel, cue);
    }

    // metrics
    e.hr.textContent = hr ? String(hr) : '--';
    const hz = hr ? hrZone(hr, st.hrMax) : null;
    const hrAutoActive = this.isHrAutoEligible() && this.lastHrStatus?.active === true;
    e.hrSub.textContent = hz
      ? (hrAutoActive ? `Z${hz.z} · ${this.lastHrStatus!.minBpm}–${this.lastHrStatus!.maxBpm}` : `Z${hz.z} · ${Math.round(hz.pct * 100)}%`)
      : (hrAutoActive ? `tgt ${this.lastHrStatus!.minBpm}–${this.lastHrStatus!.maxBpm}` : 'bpm');
    e.mHr.style.setProperty('--c', hz ? ZONE_COLOR[hz.z] : '#8a94a3');
    const distM = this.rec?.lastDist ?? 0;
    const avgMph = elapsed > 0 && distM > 0 ? (distM / elapsed) * 2.236936 : 0;
    const paceStr = fmtPace(paceSecPerMile(elapsed, distM));
    let wbPowerSub = 'watts';
    let wbCadSub = 'rpm';
    if (isTread) {
      const mWLbl = e.mW.querySelector('small');
      if (mWLbl) mWLbl.textContent = src === 'manual' ? 'SET SPEED' : src === 'gps' ? 'GPS SPEED' : 'BELT SPEED';
      const mCadLbl = e.mCad.querySelector('small');
      if (mCadLbl) mCadLbl.textContent = src === 'gps' ? 'ELEV GAIN' : 'INCLINE';

      const livePace = mphS >= 0.4 ? `${fmtPace(3600 / mphS)} /mi` : '';
      wbPowerSub = shown?.mph != null && !ready
        ? `target ${shown.mph.toFixed(1)} mph${livePace ? ` · ${livePace}` : ''}`
        : (livePace || 'mph');
      e.w.textContent = mphS.toFixed(1);
      e.wSub.textContent = isTreadCockpit ? (livePace || 'mph') : wbPowerSub;
      if (src === 'gps') {
        const vertFt = this.liveVertGainFt();
        e.cad.textContent = `+${vertFt} ft`;
        e.cadSub.textContent = gpsSample?.alt != null ? `alt ${Math.round(gpsSample.alt * 3.28084)} ft` : 'GPS';
        wbCadSub = e.cadSub.textContent;
        e.mW.dataset.level = cue.level;
        e.mCad.dataset.level = 'idle';
      } else {
        const inc = src === 'manual' ? manualPace!.inclinePct : (bike ? live.incline : 0);
        e.cad.textContent = `${inc.toFixed(1)}%`;
        const cadTxt = src === 'smart' && bike && live.cad > 0 ? `${Math.round(live.cad)} spm` : '';
        wbCadSub = shown?.incline != null && !ready
          ? `target ${shown.incline.toFixed(1)}%${cadTxt ? ` · ${cadTxt}` : ''}`
          : (cadTxt || 'grade');
        e.cadSub.textContent = isTreadCockpit
          ? (cadTxt || (shown?.incline != null ? `tgt ${shown.incline.toFixed(1)}%` : 'grade'))
          : wbCadSub;
        e.mW.dataset.level = cue.level;
        e.mCad.dataset.level = running && bike && shown?.incline != null
          ? (Math.abs(inc - shown.incline) >= 0.5 ? (hrAutoActive ? 'idle' : 'warn') : 'ok')
          : 'idle';
      }
    } else {
      e.w.textContent = String(Math.round(wS));
      e.wSub.textContent = shown?.watts != null && !ready
        ? `target ${targetWatts(shown)} W${live.lvl > 0 ? ` · Lvl ${Math.round(live.lvl)}` : ''}`
        : shown?.rpm != null && !ready
        ? `target ${segWatts(shown)}`
        : (this.eq === 'spin' && live.lvl > 0 ? `Lvl ${Math.round(live.lvl)}` : 'watts');
      e.cad.textContent = String(Math.round(cadS));
      e.cadSub.textContent = shown?.watts != null && shown.rpm != null
        ? `ideal ~${rpmTxt(shown)}`
        : shown?.rpm != null ? `target ${rpmTxt(shown)}` : 'rpm';
      e.mCad.dataset.level = cue.level;
      e.mW.dataset.level = cue.level === 'bad' ? 'bad' : 'idle';
      wbPowerSub = e.wSub.textContent || 'watts';
      wbCadSub = e.cadSub.textContent || 'rpm';
    }
    if (e.trimLbl) {
      const lbl = formatHudTrimLabel(p, this.sessionTarget, this.initialTarget);
      if (lbl) e.trimLbl.textContent = lbl;
    }
    if (e.repLbl) {
      const bounds = repBounds(p, this.defaultReps, ready ? -1 : index, ready);
      if (this.ratioBtns.length) {
        e.repLbl.innerHTML = `<b>${bounds.curReps}</b><small>${bounds.curReps === 1 ? 'REP' : 'REPS'}</small>`;
        const curRatio = detectGallowayRatio(p.segments, ready ? 0 : Math.max(0, index));
        const inCooldown = !ready && seg?.kind === 'cooldown';
        for (const btn of this.ratioBtns) {
          const activeRatio = btn.dataset.ratio === curRatio;
          btn.classList.toggle('on', activeRatio);
          btn.setAttribute('aria-pressed', activeRatio ? 'true' : 'false');
          btn.disabled = inCooldown;
        }
      } else {
        const fmt = formatHudRepLabel(bounds.curReps, this.defaultReps);
        e.repLbl.innerHTML = fmt.delta
          ? `${esc(fmt.main)} · <span class="rep-delta">${esc(fmt.delta)}</span>`
          : esc(fmt.main);
      }
      if (e.repDec) (e.repDec as HTMLButtonElement).disabled = bounds.curReps <= bounds.minReps;
      if (e.repInc) (e.repInc as HTMLButtonElement).disabled = bounds.curReps >= bounds.maxReps;
    }
    if (e.lvlLbl && live.lvl > 0) {
      const shownLvl = live.tlvl > 0 ? live.tlvl : Math.round(live.lvl);
      e.lvlLbl.textContent = `GEAR LVL ${shownLvl}`;
    }

    // strip
    e.sEl.textContent = hms(elapsed);
    if (isTread) {
      if (e.ovText) e.ovText.textContent = distM >= 16 ? `avg ${paceStr} /mi` : 'avg --:-- /mi';
      e.sCal.textContent = (distM / 1609.344).toFixed(2);
      if (p.segments.length) {
        const totSec = totalSeconds(p);
        const remSec = ready ? totSec : complete ? 0 : this.engine.remainingNominal(Date.now());
        if (e.sTot) e.sTot.textContent = hms(totSec);
        if (e.sLeft) e.sLeft.textContent = `−${hms(remSec)}`;
        const planMi = plannedDistanceMiles(p);
        const remMi = ready ? planMi : complete ? 0 : remainingDistanceMiles(p.segments, index, into);
        if (e.sDistTot) e.sDistTot.textContent = planMi.toFixed(2);
        if (e.sDistLeft) e.sDistLeft.textContent = `−${remMi.toFixed(2)} mi`;
      }
    } else {
      e.sLeft.textContent = p.segments.length ? mmss(this.engine.remainingNominal(Date.now())) : String(Math.round(this.rec?.meta.maxW ?? 0));
      e.sAvg.textContent = String(Math.round(this.rec?.avgW ?? 0));
      e.sCal.textContent = String(Math.round(this.rec?.lastKcal ?? 0));
      e.sX.textContent = p.zone === 'Z5' ? mmss(this.rec?.z5Seconds ?? 0) : ((this.rec?.lastDist ?? 0) / 1609.344).toFixed(2);
    }

    // metronome / chime button
    if (isTread) {
      e.metro.classList.toggle('on', st.chime);
      e.metro.classList.remove('playing');
      e.metroTxt.textContent = st.chime ? 'CHIME ON' : 'CHIME OFF';
    } else {
      e.metro.classList.toggle('on', st.metroEnabled);
      e.metro.classList.toggle('playing', running && playing);
      e.metroTxt.textContent = !st.metroEnabled ? 'OFF'
        : running && playing && bpm ? `${Math.round(bpm)} BPM`
        : st.metroMode === 'whole' ? 'ON' : 'ARMED';
    }

    e.sigNote.textContent = isTread && src === 'manual'
      ? 'Manual treadmill · logging prescribed pace'
      : !bike
        ? bikeStatusNote() || `Waiting for ${isTread ? 'Horizon T101 Pod' : this.eq === 'spin' ? 'SS2K Spin' : 'AirBike'} signal…`
        : '';

    e.skip.hidden = this.isFreeTread || !(running && seg && (seg.kind === 'rest' || seg.kind === 'warmup'));
    e.skip.textContent = seg?.kind === 'warmup' ? 'SKIP WARM-UP' : 'READY ▶';
    if (this.engine.state === 'paused') {
      e.go.textContent = 'PAUSED';
    } else if (running) {
      e.go.textContent = 'PAUSE';
    }

    if (running || this.engine.state === 'paused') {
      if (this.isGpsRun) {
        if (this.wbActive) {
          this.wbActive = false;
          this.lastWbPushAt = 0;
          this.lastWbSig = '';
          setWallboardCardioState(null);
        }
      } else {
        const gs = this.gateState;
        const hrGateLimit = gs?.waiting && !gs.timerOnly ? gs.hrLimit : null;
        const hrWbSig = hrAutoActive && this.lastHrStatus
          ? `${this.lastHrStatus.state}:${this.lastHrStatus.commandedInclinePct}:${this.lastHrStatus.wallboardLabel}`
          : '';
        const wbSig = `${this.engine.state}|${index}|${e.ph.textContent}|${e.tag.textContent}|${e.cd.textContent}|${targetText}|${cue.level}|${hrGateLimit ?? ''}|${this.wbProfileSegs.length}|${hrWbSig}`;
        const nowMs = Date.now();
        if (wbSig !== this.lastWbSig || nowMs - this.lastWbPushAt >= 1000) {
          this.lastWbSig = wbSig;
          this.lastWbPushAt = nowMs;
          this.wbActive = true;
          const k = shown?.kind;
          const tone = this.engine.state === 'paused' ? 'done'
            : k === 'work' || k === 'steady' ? 'work'
            : k === 'rest' ? 'rest'
            : k === 'float' ? 'float'
            : k === 'cooldown' ? 'cool'
            : 'warm';
          const totalPlan = totalSeconds(p);
          const plainFillPct = !p.segments.length && !isTreadFree
            ? p.goal?.type === 'time'
              ? Math.min(100, (elapsed / Math.max(1, this.goal * 60)) * 100)
              : p.goal?.type === 'cal'
                ? Math.min(100, ((this.rec?.lastKcal ?? 0) / Math.max(1, this.goal)) * 100)
                : undefined
            : undefined;
          const samps = this.rec?.samples ?? [];
          const mKey = `${samps.length}:${index}:${p.id}:${p.segments.length}:${this.sessionTarget ?? ''}:${Math.round(st.ftp)}:${Math.round(st.hrMax)}`;
          if (mKey !== this.wbMetricsKey) {
            this.wbMetricsKey = mKey;
            const traceDenom = Math.max(totalPlan, elapsed, samps.length, 1);
            const hrZones = buildCardioHrZones(samps, st.hrMax);
            const hrTrace = buildCardioHrTrace(samps, traceDenom, st.hrMax);
            const isBillat = p.id === 'b6030' || p.id === 'spin-b6030';
            const repSplits = (p.zone === 'Z5' || p.group === 'hiit') && p.segments.length > 0
              ? buildCardioRepSplits({
                  segments: this.engine.segments(elapsed),
                  curIndex: index,
                  samples: samps,
                  elapsedSec: elapsed,
                  isBillat,
                })
              : undefined;
            const avgWRounded = Math.round(this.rec?.avgW ?? 0);
            const avgHrRounded = Math.round(this.rec?.avgHr ?? 0);
            const z2Stats = p.zone === 'Z2'
              ? buildCardioZ2Stats({
                  samples: samps,
                  ftp: st.ftp,
                  avgW: avgWRounded,
                  avgHr: avgHrRounded,
                  hasHr: samps.some((x) => x.hr > 30),
                })
              : undefined;
            this.wbMetricsCache = { hrZones, hrTrace, repSplits, z2Stats };
          }
          const mc = this.wbMetricsCache!;
          const nextPlain = isTreadFree
            ? `${e.txKicker.textContent}: ${e.txPhase.textContent} · ${this.freestyle.mode === 'run' ? this.freestyle.restMph.toFixed(1) : this.freestyle.runMph.toFixed(1)} mph`
            : !p.segments.length
              ? ''
              : ready
                ? `FIRST UP: ${p.segments[0].label}`
                : next
                  ? `NEXT: ${next.label}${next.mph != null ? ` · ${next.mph.toFixed(1)} mph${next.incline != null ? ` · ${next.incline.toFixed(1)}%` : ''}` : next.watts != null ? ` · ${Math.round(next.watts)} W` : next.rpm != null ? ` · ${rpmTxt(next)} RPM${next.allOut ? '' : ` · ${targetWatts(next)} W`}` : ' · full rest'}`
                  : 'LAST BLOCK';
          const overviewLeft = p.segments.length
            ? formatProgramOverview(p)
            : isTreadFree
              ? (e.ovText?.textContent || 'FREESTYLE · OPEN')
              : p.goal ? `Goal: ${this.goal} ${p.goal.unit}` : isTread ? 'Free Run / Walk' : 'Free Ride';

          setWallboardCardioState({
            title: this.guest ? `GUEST · ${p.name}` : p.name,
            phase: e.ph.textContent || 'CARDIO',
            phaseTone: tone,
            repText: e.tag.textContent || '',
            countdownText: e.cd.textContent || '0:00',
            targetText,
            watts: wS,
            targetWatts: shown ? targetWatts(shown) : null,
            rpm: cadS,
            targetRpm: shown?.rpm ?? null,
            ...(isTread ? {
              speedMph: Number(mphS.toFixed(1)),
              inclinePct: Number((src === 'manual' ? manualPace!.inclinePct : (bike ? live.incline : 0)).toFixed(1)),
              avgMph: Number(avgMph.toFixed(1)),
              paceText: paceStr,
            } : {}),
            elapsedSec: elapsed,
            kcal: this.rec?.lastKcal ?? 0,
            z5Sec: this.rec?.z5Seconds ?? 0,
            paused: this.engine.state === 'paused',
            zone: p.zone,
            equipment: this.eq,
            phaseColor: color,
            overviewLeft,
            overviewRight: e.ovRight.textContent || '',
            countdownLabel: e.cdLabel.textContent || '',
            countdownHot: e.cd.classList.contains('hot'),
            nextText: nextPlain,
            cueText: cue.text || '',
            cueLevel: cue.level,
            gauge: gaugeModel,
            profile: {
              segs: this.wbProfileSegs,
              curIndex: isTreadFree ? Math.max(0, this.wbProfileSegs.length - 1) : index,
              headPct: Number(headPct.toFixed(2)),
              ftpLinePct: Number((FTP_LINE_H * 100).toFixed(2)),
              ftpW: Math.round(st.ftp),
              ...(plainFillPct != null ? { plainFillPct: Number(plainFillPct.toFixed(2)) } : {}),
              ...(mc.hrTrace ? { hrTrace: mc.hrTrace.pts, hrMin: mc.hrTrace.min, hrMax: mc.hrTrace.max } : {}),
            },
            powerSub: wbPowerSub,
            cadSub: wbCadSub,
            remainingSec: p.segments.length
              ? this.engine.remainingNominal(nowMs)
              : p.goal?.type === 'time'
                ? Math.max(0, this.goal * 60 - elapsed)
                : null,
            avgW: Math.round(this.rec?.avgW ?? 0),
            maxW: Math.round(this.rec?.meta.maxW ?? 0),
            distMi: Number(((this.rec?.lastDist ?? 0) / 1609.344).toFixed(2)),
            avgHr: Math.round(this.rec?.avgHr ?? 0),
            maxHr: Math.round(this.rec?.meta.maxHr ?? 0),
            hrGateLimit,
            hrAuto: hrAutoActive && this.lastHrStatus
              ? {
                  active: true,
                  state: this.lastHrStatus.state,
                  minBpm: this.lastHrStatus.minBpm,
                  maxBpm: this.lastHrStatus.maxBpm,
                  targetInclinePct: this.lastHrStatus.commandedInclinePct,
                  label: this.lastHrStatus.wallboardLabel,
                  tone: this.lastHrStatus.wallboardTone,
                }
              : null,
            hrZones: mc.hrZones,
            ...(mc.repSplits ? { repSplits: mc.repSplits } : {}),
            ...(mc.z2Stats ? { z2Stats: mc.z2Stats } : {}),
          });
        }
      }
    }
  }

  /** Incremental GPS/incline vertical climb cache so 10 Hz `paint()` never rescans the full samples array. */
  private liveVertGainFt(): number {
    const rec = this.rec;
    const samples = rec?.samples ?? [];
    if (!rec || samples.length < 2) {
      this.vertCacheLen = 0;
      this.vertCacheFt = 0;
      return 0;
    }
    if (rec.meta.id !== this.vertCacheRecId || samples.length < this.vertCacheLen) {
      this.vertCacheRecId = rec.meta.id;
      this.vertCacheLen = 0;
      this.vertCacheHasInc = false;
      this.vertCacheElevM = 0;
      this.vertCacheAnchorAlt = null;
      this.vertCacheFt = 0;
    }
    if (samples.length === this.vertCacheLen) return this.vertCacheFt;

    const prevLen = this.vertCacheLen;
    if (!this.vertCacheHasInc) {
      for (let i = prevLen; i < samples.length; i++) {
        if (samples[i].inc !== undefined) {
          this.vertCacheHasInc = true;
          let elevM = 0;
          for (let j = 1; j < samples.length; j++) {
            const dd = Math.max(0, samples[j].dist - samples[j - 1].dist);
            const inc = Math.max(0, samples[j].inc ?? 0);
            if (dd > 0 && inc > 0) elevM += dd * (inc / 100);
          }
          this.vertCacheElevM = elevM;
          this.vertCacheLen = samples.length;
          this.vertCacheFt = Math.round(elevM * 3.28084);
          return this.vertCacheFt;
        }
      }
      for (let i = prevLen; i < samples.length; i++) {
        const alt = samples[i].alt;
        if (alt == null || !Number.isFinite(alt)) continue;
        if (this.vertCacheAnchorAlt == null) {
          this.vertCacheAnchorAlt = alt;
          continue;
        }
        const diff = alt - this.vertCacheAnchorAlt;
        if (diff >= 2.0) {
          this.vertCacheElevM += diff;
          this.vertCacheAnchorAlt = alt;
        } else if (diff <= -2.0) {
          this.vertCacheAnchorAlt = alt;
        }
      }
    } else {
      for (let i = Math.max(1, prevLen); i < samples.length; i++) {
        const dd = Math.max(0, samples[i].dist - samples[i - 1].dist);
        const inc = Math.max(0, samples[i].inc ?? 0);
        if (dd > 0 && inc > 0) this.vertCacheElevM += dd * (inc / 100);
      }
    }
    this.vertCacheLen = samples.length;
    this.vertCacheFt = Math.round(this.vertCacheElevM * 3.28084);
    return this.vertCacheFt;
  }

  /** Lazily caches `.tl` track and `.tl-seg` offsets on resize or segment rebuild to avoid 10 Hz forced layout. */
  private readTimelineGeom(): { trackW: number; segs: { left: number; width: number }[] } | null {
    if (this.tlGeom && this.tlGeom.trackW > 0 && this.tlGeom.segs.length === this.tlSegEls.length) {
      return this.tlGeom;
    }
    const track = this.el.tl;
    if (!track || !this.tlSegEls.length) return null;
    const trackW = track.clientWidth;
    if (trackW <= 0) return null;
    const segs = this.tlSegEls.map((el) => ({ left: el.offsetLeft, width: el.offsetWidth }));
    this.tlGeom = { trackW, segs };
    return this.tlGeom;
  }

  /**
   * Timeline head position (0..100%) locked directly to the rendered `.tl-seg` element geometry so
   * flex `gap` and `min-width` on high-segment-count workouts (e.g. Billat 60/30) never desync the head.
   */
  private timelineHeadPct(
    index: number,
    seg: Segment | null,
    into: number,
    complete: boolean,
    ready: boolean,
    total: number,
  ): number {
    if (ready || !seg || !total) return 0;
    const segs = this.p.segments;
    if (!segs.length) return 0;
    const segIdx = complete ? segs.length - 1 : Math.max(0, Math.min(segs.length - 1, index));
    const nominal = segs[segIdx]?.seconds ?? seg.seconds;
    const len = this.gateState?.waiting ? nominal : Math.max(1, seg.seconds);
    const frac = complete ? 1 : Math.min(1, Math.max(0, into / len));

    const geom = this.readTimelineGeom();
    const box = geom?.segs[segIdx];
    if (geom && box && box.width > 0) {
      const headPx = box.left + frac * box.width;
      return Math.min(100, Math.max(0, (headPx / geom.trackW) * 100));
    }

    let before = 0;
    for (let i = 0; i < segIdx; i++) before += segs[i].seconds;
    return Math.min(100, ((before + frac * nominal) / total) * 100);
  }

  private freestyleHeadPct(elapsed: number, ready: boolean): number {
    if (ready) return 0;
    const segs = freestyleToSegments(this.freestyle, elapsed, false);
    const curIdx = segs.length - 1;
    const curSeg = segs[curIdx];
    const into = Math.max(0, elapsed - this.freestyle.blockStartSec);
    const frac = this.freestyle.mode === 'rest' && this.freestyle.restCountdownSec != null
      ? Math.min(1, Math.max(0, into / Math.max(1, curSeg?.seconds ?? 1)))
      : 1;
    const geom = this.readTimelineGeom();
    const box = geom?.segs[curIdx];
    if (geom && box && box.width > 0) {
      const headPx = box.left + frac * box.width;
      return Math.min(100, Math.max(0, (headPx / geom.trackW) * 100));
    }
    return 100;
  }

  /** Center-bar: target in the middle, or dual-target ramp bar during the 5 s ramp-up transition. */
  private paintGaugeModel(m: ReturnType<typeof computeGaugeModel>, cue: Cue): void {
    const e = this.el;
    if (m.off) {
      e.gauge.classList.add('off');
      e.gauge.classList.remove('ramp');
      e.gauge.dataset.level = 'idle';
      e.gZone.style.width = '0%';
      e.gHiZone.style.width = '0%';
      e.gNeedle.style.left = '50%';
      return;
    }
    e.gauge.classList.remove('off');
    e.gauge.classList.toggle('ramp', m.ramp);
    e.gZone.style.left = `${m.zoneLeftPct}%`;
    e.gZone.style.width = `${m.zoneWidthPct}%`;
    e.gNeedle.style.left = `${m.needlePct}%`;
    if (m.ramp && m.loMarkPct != null && m.hiMarkPct != null) {
      e.gHiZone.style.left = `${m.hiZoneLeftPct}%`;
      e.gHiZone.style.width = `${m.hiZoneWidthPct}%`;
      e.gLo.style.left = `${m.loMarkPct}%`;
      e.gLoLbl.textContent = m.loLabel;
      e.gHi.style.left = `${m.hiMarkPct}%`;
      e.gHiLbl.textContent = m.hiLabel;
    }
    e.gauge.dataset.level = cue.level;
  }

  // ------------------------------------------------------------------ summary / save

  private async showSummary(): Promise<void> {
    this.view = 'summary';
    this.offChips?.();
    this.offChips = null;
    const rec = this.rec;
    const meta = rec ? await rec.finalizeAsync() : null;
    if (this.dead) return;
    if (!rec || !meta || meta.seconds < 5) {
      this.root.innerHTML = `${topbar({})}<main class="page"><section class="card"><h3>Nothing recorded</h3><p>The workout ended before any data was captured.</p>
        <a class="btn primary" href="${this.guest ? `#/${this.eq}` : '#/'}">${this.guest ? 'Back' : 'Back to Home'}</a></section></main>`;
      if (meta && !this.guest) void discard(meta.id);
      return;
    }
    const finalSegs = this.isFreeTread
      ? freestyleToSegments(this.freestyle, this.engine.elapsed(Date.now()), false)
      : this.engine.segments(this.engine.elapsed(Date.now()));
    const reps = repStats(finalSegs, rec.samples);
    const note = repNote(reps);
    const hrNote = this.hrAuto && this.hrUsedInSession && this.lastHrStatus
      ? formatHrAutoSummaryNote(this.lastHrStatus, true)
      : '';
    const combinedNote = [note, hrNote].filter(Boolean).join(' · ');
    if (combinedNote && !this.guest) { meta.notes = combinedNote; void putMeta(meta); }
    const avgCad = rec.samples.length ? rec.samples.reduce((a, x) => a + x.cad, 0) / rec.samples.length : 0;
    let stats: [string, string][];
    if (this.eq === 'treadmill') {
      const distM = meta.distanceM ?? rec.lastDist;
      const avgMph = meta.seconds > 0 && distM > 0 ? (distM / meta.seconds) * 2.236936 : 0;
      const paceStr = fmtPace(paceSecPerMile(meta.seconds, distM));
      const hasGps = !!meta.outdoor || rec.samples.some((x) => x.lat !== undefined);
      const incSamps = rec.samples.filter((x) => x.inc !== undefined);
      const avgInc = incSamps.length ? incSamps.reduce((a, x) => a + (x.inc ?? 0), 0) / incSamps.length : 0;
      const elevFt = computeRuckVertGainFt(rec.samples);
      const hrBandStat: [string, string][] = this.hrAuto && this.hrUsedInSession && this.lastHrStatus
        ? (() => {
            const aero = computeRuckAerobicStats(rec.samples, getSettings().hrMax, {
              minBpm: this.lastHrStatus!.minBpm,
              maxBpm: this.lastHrStatus!.maxBpm,
            });
            return aero.z2HrPct != null
              ? [['IN TARGET HR', `${aero.z2HrPct}% (${this.lastHrStatus!.minBpm}–${this.lastHrStatus!.maxBpm})`]]
              : [];
          })()
        : [];
      stats = [
        ['AVG SPEED', `${avgMph.toFixed(1)} mph`],
        ['AVG PACE', `${paceStr} /mi`],
        ['DISTANCE', `${(distM / 1609.344).toFixed(2)} mi`],
        ...(hasGps ? [] : [['AVG INCLINE', `${avgInc.toFixed(1)}%`] as [string, string]]),
        ...hrBandStat,
        ['ELEV GAIN', `${elevFt} ft`],
        ['AVG HR', meta.avgHr ? `${Math.round(meta.avgHr)}` : '--'],
        ['MAX HR', meta.maxHr ? `${Math.round(meta.maxHr)}` : '--'],
        ['CALORIES', `${Math.round(rec.lastKcal)}`],
        this.p.zone === 'Z5' ? ['Z5 BANK (≥90%)', mmss(rec.z5Seconds)] : ['TIME', hms(meta.seconds)],
      ];
    } else {
      stats = [
        ['AVG POWER', `${Math.round(meta.avgW)} W`],
        ['MAX POWER', `${Math.round(meta.maxW)} W`],
        ['AVG CADENCE', `${Math.round(avgCad)} rpm`],
        ['AVG HR', meta.avgHr ? `${Math.round(meta.avgHr)}` : '--'],
        ['MAX HR', meta.maxHr ? `${Math.round(meta.maxHr)}` : '--'],
        ['WORK', `${Math.round(meta.kj)} kJ`],
        [this.eq === 'spin' ? 'SPIN CAL' : 'ASSAULT CAL', `${Math.round(rec.lastKcal)}`],
        ['DISTANCE', `${(rec.lastDist / 1609.344).toFixed(2)} mi`],
        this.p.zone === 'Z5' ? ['Z5 BANK (≥90%)', mmss(rec.z5Seconds)] : ['TIME', hms(meta.seconds)],
      ];
    }
    const extraHtml = this.eq === 'treadmill' ? '' : repTable(reps);
    if (this.guest) {
      renderSummary(this.root, {
        title: `Guest · ${this.p.name}`,
        meta,
        stats,
        extra: extraHtml,
        backHref: `#/${this.eq}`,
        guest: true,
        samples: rec.samples,
        segments: finalSegs,
        kcal: Math.round(rec.lastKcal),
      });
      return;
    }
    let z5HistoryObs: Z5Observation[] = [];
    if (this.eq === 'airbike' && isAirbikeZ5Program(this.baseProgram.id)) {
      try {
        const hrMaxCfg = getSettings().hrMax;
        const cutoffMs = meta.startEpochMs - 90 * 86_400_000;
        const metas = await allMeta();
        if (this.dead) return;
        const candidates = metas.filter((m) =>
          m.id !== meta.id
          && m.status === 'saved'
          && m.equipment === 'airbike'
          && isAirbikeZ5Program(m.programId)
          && m.startEpochMs >= cutoffMs
          && m.startEpochMs <= meta.startEpochMs);
        const loaded = await Promise.all(candidates.map(async (m) => {
          const samps = await getSamples(m.id).catch(() => []);
          return extractAirbikeZ5Observation({ meta: m, samples: samps, hrMax: hrMaxCfg });
        }));
        if (this.dead) return;
        z5HistoryObs = loaded.filter((o): o is Z5Observation => o != null);
      } catch {
        // Proceed with today's observation alone if historical IDB load fails.
      }
    }

    renderSummary(this.root, {
      title: this.p.name,
      meta,
      stats,
      extra: extraHtml,
      backHref: `#/${this.eq}`,
      samples: rec.samples,
      segments: finalSegs,
      kcal: Math.round(rec.lastKcal),
      progression: (rpe) => {
        if (this.storedTarget == null || this.sessionTarget == null) return null;
        const st = getSettings();
        const base = evaluateCardioProgression({
          program: this.baseProgram,
          storedTarget: this.storedTarget,
          sessionTarget: this.sessionTarget,
          elapsedSec: meta.seconds,
          totalPlannedSec: totalSeconds(this.p),
          z5Seconds: rec.z5Seconds,
          maxHr: meta.maxHr,
          hrMax: st.hrMax,
          rpe,
        });
        if (!base || this.eq !== 'airbike' || !isAirbikeZ5Program(this.baseProgram.id)) return base;
        const todayObs = extractAirbikeZ5Observation({
          meta,
          samples: rec.samples,
          hrMax: st.hrMax,
          rpeOverride: rpe,
        });
        const allObs = todayObs ? [...z5HistoryObs, todayObs] : z5HistoryObs;
        if (!allObs.length) return base;
        const est = estimateAirbikeZ5Targets({
          observations: allObs,
          storedTargets: st.programTargets,
          hrMax: st.hrMax,
          nowMs: meta.startEpochMs,
          excludeProgramId: this.baseProgram.id,
          anchorTarget: { programId: this.baseProgram.id, rpm: base.nextTarget },
        });
        if (!est || !est.siblingUpdates.length) return base;
        return {
          ...base,
          relatedTargets: est.siblingUpdates,
          defaultApply: base.kind === 'ease' ? base.defaultApply : true,
        };
      },
      onApplyProgression: (adv) => {
        const cur = getSettings().programTargets ?? {};
        const next: Record<string, number> = { ...cur };
        if (adv.kind !== 'hold') next[adv.programId] = adv.nextTarget;
        for (const rel of adv.relatedTargets ?? []) {
          next[rel.programId] = rel.nextTarget;
        }
        updateSettings({ programTargets: next });
      },
    });
  }
}

function segTarget(g: Segment): string {
  if (g.mph != null) return `${g.mph.toFixed(1)} mph${g.incline != null ? ` · ${g.incline.toFixed(1)}%` : ''}`;
  if (g.watts != null) return `${Math.round(g.watts)} W${g.rpm != null ? ` · ~${fmtRpm(g.rpm)} RPM` : ''}`;
  if (g.rpm == null) return 'full rest';
  return g.allOut ? `${rpmTxt(g)} RPM · all out` : `${rpmTxt(g)} RPM · ${segWatts(g)}`;
}
const segWatts = (g: Segment): string => `${targetWatts(g) ?? 0} W`;

const mmssR = (s: number): string => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`;

/** Per-rep progress table for the summary (power / peak HR per work rep, real recovery length and end HR). */
function repTable(reps: RepStat[]): string {
  const work = reps.filter((r) => r.kind === 'work');
  if (!work.length) return '';
  const rest = reps.filter((r) => r.kind === 'rest');
  const rows = work.map((w, i) => {
    const r = rest[i];
    return `<tr><td>${w.n}</td><td>${Math.round(w.avgW)} W</td><td>${w.hrPeak || '--'}</td><td>${r ? mmssR(r.sec) : '--'}</td><td>${r?.hrEnd || '--'}</td></tr>`;
  }).join('');
  return `<h2 class="sec">REPS &amp; RECOVERY</h2><section class="card reps"><table><thead><tr><th>#</th><th>AVG</th><th>PEAK HR</th><th>REST</th><th>HR AT END</th></tr></thead><tbody>${rows}</tbody></table></section>`;
}
