import type { Program } from './programs';

/** User-editable HR Auto-Incline preferences (shared across Indoor Ruck & Smart Treadmill). */
export interface HrInclinePrefs {
  minBpm: number;
  maxBpm: number;
  minInclinePct: number;
  maxInclinePct: number;
}

export const DEFAULT_HR_INCLINE_PREFS: HrInclinePrefs = {
  minBpm: 120,
  maxBpm: 135,
  minInclinePct: 0.0,
  maxInclinePct: 10.0,
};

export interface HrInclinePreset {
  id: string;
  label: string;
  sub: string;
  minBpm: number;
  maxBpm: number;
}

export const HR_INCLINE_PRESETS: readonly HrInclinePreset[] = [
  { id: 'z2_ruck', label: 'Z2 Ruck', sub: '120–135 bpm', minBpm: 120, maxBpm: 135 },
  { id: 'easy', label: 'Easy Z1/Z2', sub: '110–125 bpm', minBpm: 110, maxBpm: 125 },
  { id: 'high_z2', label: 'High Z2', sub: '125–140 bpm', minBpm: 125, maxBpm: 140 },
];

export const HR_BAND_MIN_BPM = 85;
export const HR_BAND_MAX_BPM = 190;
export const HR_BAND_MIN_WIDTH = 6;
export const HR_INCLINE_HW_MIN = 0.0;
export const HR_INCLINE_HW_MAX = 10.0;
export const HR_INCLINE_STEP = 0.5;

export function clampHrInclinePct(v: number): number {
  const r = Math.round(v * 2) / 2;
  return Math.max(HR_INCLINE_HW_MIN, Math.min(HR_INCLINE_HW_MAX, r));
}

export function clampHrBand(
  minBpm: number,
  maxBpm: number,
  anchor: 'min' | 'max' = 'min',
): { minBpm: number; maxBpm: number } {
  let lo = Math.round(Number.isFinite(minBpm) ? minBpm : DEFAULT_HR_INCLINE_PREFS.minBpm);
  let hi = Math.round(Number.isFinite(maxBpm) ? maxBpm : DEFAULT_HR_INCLINE_PREFS.maxBpm);
  lo = Math.max(HR_BAND_MIN_BPM, Math.min(HR_BAND_MAX_BPM - HR_BAND_MIN_WIDTH, lo));
  hi = Math.max(HR_BAND_MIN_BPM + HR_BAND_MIN_WIDTH, Math.min(HR_BAND_MAX_BPM, hi));
  if (hi - lo < HR_BAND_MIN_WIDTH) {
    if (anchor === 'min') {
      hi = Math.min(HR_BAND_MAX_BPM, lo + HR_BAND_MIN_WIDTH);
      lo = hi - HR_BAND_MIN_WIDTH;
    } else {
      lo = Math.max(HR_BAND_MIN_BPM, hi - HR_BAND_MIN_WIDTH);
      hi = lo + HR_BAND_MIN_WIDTH;
    }
  }
  return { minBpm: lo, maxBpm: hi };
}

export function sanitizeHrInclinePrefs(raw: unknown): HrInclinePrefs {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    return { ...DEFAULT_HR_INCLINE_PREFS };
  }
  const r = raw as Partial<HrInclinePrefs>;
  const band = clampHrBand(
    typeof r.minBpm === 'number' ? r.minBpm : DEFAULT_HR_INCLINE_PREFS.minBpm,
    typeof r.maxBpm === 'number' ? r.maxBpm : DEFAULT_HR_INCLINE_PREFS.maxBpm,
  );
  let minInc = typeof r.minInclinePct === 'number' && Number.isFinite(r.minInclinePct)
    ? clampHrInclinePct(r.minInclinePct)
    : DEFAULT_HR_INCLINE_PREFS.minInclinePct;
  let maxInc = typeof r.maxInclinePct === 'number' && Number.isFinite(r.maxInclinePct)
    ? clampHrInclinePct(r.maxInclinePct)
    : DEFAULT_HR_INCLINE_PREFS.maxInclinePct;
  if (maxInc < minInc) {
    maxInc = minInc;
  }
  if (minInc > maxInc) {
    minInc = maxInc;
  }
  return {
    minBpm: band.minBpm,
    maxBpm: band.maxBpm,
    minInclinePct: minInc,
    maxInclinePct: maxInc,
  };
}

/**
 * True for Smart Treadmill programs where steady-state HR-driven incline belongs:
 * steady-state Z2 walks/climbs (`tread-incline-z2`, `tread-ruck-climb`, custom steady programs)
 * and Freestyle (`tread-free`, opt-in). Excludes Galloway run-walk & Z5 interval programs.
 */
export function isHrInclineEligibleProgram(p: Pick<Program, 'id' | 'equipment' | 'segments'>): boolean {
  if (p.equipment !== 'treadmill') return false;
  if (p.id === 'tread-free') return true;
  return p.segments.some((g) => g.kind === 'steady');
}

/** Steady-state Z2 treadmill programs default HR Auto-Incline ON; Freestyle defaults OFF (opt-in). */
export function defaultHrInclineEnabledForProgram(p: Pick<Program, 'id' | 'equipment' | 'segments'>): boolean {
  return p.equipment === 'treadmill' && p.id !== 'tread-free' && p.segments.some((g) => g.kind === 'steady');
}

export interface HrInclineConfig extends HrInclinePrefs {
  enabled: boolean;
  /** Athlete HRmax for hard safety ceiling fallback. */
  athleteHrMax: number;
  /** Initial moving-belt warm-up hold before UPWARD nudges (s). */
  warmupSec: number;
  /** Minimum moving-belt seconds before an early safety DOWNWARD nudge during warm-up (s). */
  earlyDownSec: number;
  /** Rolling HR smoothing window (s). */
  avgWindowSec: number;
  /** Minimum valid 1 Hz HR samples required inside avgWindowSec before nudging. */
  minValidSamples: number;
  /** Continuous seconds below minBpm before nudging UP. */
  dwellUpSec: number;
  /** Continuous seconds above maxBpm before nudging DOWN. */
  dwellDownSec: number;
  /** Continuous seconds urgently high before fast -1.0% relief. */
  dwellUrgentDownSec: number;
  /** Cooldown after UP nudge before another UP nudge (s). */
  cooldownUpSec: number;
  /** Cooldown after DOWN nudge before another DOWN nudge (s). */
  cooldownDownSec: number;
  /** Cooldown after DOWN nudge before reversing UP — anti-hunting hysteresis (s). */
  cooldownReverseUpSec: number;
  /** Cooldown after UP nudge before reversing DOWN (normal high) (s). */
  cooldownReverseDownSec: number;
  /** Cooldown between urgent relief DOWN steps (s). */
  cooldownUrgentDownSec: number;
  /** Hold after user adjusts incline on phone cockpit (s). */
  manualInclineHoldSec: number;
  /** Hold after user adjusts speed on phone cockpit (s). */
  manualSpeedHoldSec: number;
  /** Hold after resuming from Pause or belt stop->restart (s). */
  resumeSettleSec: number;
  /** BPM above maxBpm triggering fast -1.0% relief. */
  urgentHighDeltaBpm: number;
  /** BPM below minBpm (with flat/falling slope) allowing +1.0% catch-up step. */
  farLowDeltaBpm: number;
  /** Rising HR slope (bpm/min) above which UP nudges defer while HR climbs naturally. */
  risingSlopeGuard: number;
  /** Falling HR slope (bpm/min) below which normal DOWN nudges defer while HR drops naturally. */
  fallingSlopeGuard: number;
  /** Physical deck vs commanded incline mismatch (%) to detect T101 console manual override. */
  consoleOverrideDeltaPct: number;
  /** Continuous seconds of deck mismatch required to trip manual console override. */
  consoleOverrideDwellSec: number;
  /** Retry backoff after failed Upper Master HTTP call (s). */
  failedRetryBackoffSec: number;
}

export const DEFAULT_HR_INCLINE_CONFIG: HrInclineConfig = {
  ...DEFAULT_HR_INCLINE_PREFS,
  enabled: false,
  athleteHrMax: 186,
  warmupSec: 210,
  earlyDownSec: 60,
  avgWindowSec: 60,
  minValidSamples: 25,
  dwellUpSec: 35,
  dwellDownSec: 30,
  dwellUrgentDownSec: 15,
  cooldownUpSec: 135,
  cooldownDownSec: 105,
  cooldownReverseUpSec: 180,
  cooldownReverseDownSec: 90,
  cooldownUrgentDownSec: 60,
  manualInclineHoldSec: 180,
  manualSpeedHoldSec: 120,
  resumeSettleSec: 90,
  urgentHighDeltaBpm: 8,
  farLowDeltaBpm: 8,
  risingSlopeGuard: 2.0,
  fallingSlopeGuard: -2.5,
  consoleOverrideDeltaPct: 1.3,
  consoleOverrideDwellSec: 15,
  failedRetryBackoffSec: 30,
};

export type HrInclineState =
  | 'off'
  | 'standby'
  | 'auto_off'
  | 'belt_stopped'
  | 'no_hr'
  | 'warmup'
  | 'in_zone'
  | 'monitoring'
  | 'settling'
  | 'manual_hold'
  | 'manual_override'
  | 'at_max'
  | 'at_min';

export type HrNudgeReason = 'low' | 'far_low' | 'high' | 'urgent_high' | 'hard_cap';

export interface HrInclineNudgeEvent {
  atMs: number;
  fromPct: number;
  toPct: number;
  deltaPct: number;
  avgHr: number;
  reason: HrNudgeReason;
}

export type HrInclineAction =
  | { type: 'none' }
  | { type: 'nudge'; nextInclinePct: number; deltaPct: number; reason: HrNudgeReason; avgHr: number }
  | { type: 'console_override'; physicalInclinePct: number }
  | { type: 'belt_restart_resync'; inclinePct: number };

export interface HrInclineStatus {
  state: HrInclineState;
  enabled: boolean;
  /** True when enabled and actively governing (or ready to govern) this workout. */
  active: boolean;
  minBpm: number;
  maxBpm: number;
  minInclinePct: number;
  maxInclinePct: number;
  commandedInclinePct: number;
  avgHr60: number | null;
  slopeBpmPerMin: number | null;
  validHrCount: number;
  holdRemainingSec: number;
  dwellProgressPct: number;
  lastNudge: HrInclineNudgeEvent | null;
  nudgeCount: number;
  minUsedInclinePct: number;
  maxUsedInclinePct: number;
  /** Compact right-side status pill text for `.tn-hrbar` (height-locked). */
  pillText: string;
  pillTone: 'idle' | 'ok' | 'info' | 'warn';
  /** Plain-English 1-line explanation for sheets & coach meta. */
  detailText: string;
  /** Compact TV Wallboard HR badge text. */
  wallboardLabel: string;
  wallboardTone: 'ok' | 'info' | 'warn';
}

export interface HrInclineTickInput {
  nowMs: number;
  running: boolean;
  /** False during Warm-Up / Cool-Down / Freestyle Rest segments so programmed blocks stay untouched. */
  phaseEligible: boolean;
  /** Short label when `phaseEligible` is false (e.g. 'WARM-UP', 'COOL-DOWN', 'REST'). */
  standbyLabel?: string;
  /** True when Auto-Tread kill switch is ON AND Upper Master (`192.168.1.10`) is online. */
  autoTreadOnline: boolean;
  /** True while `TreadmillDeckSession` still has a queued or in-flight belt-start target. */
  targetPending?: boolean;
  bikeFresh: boolean;
  liveMph: number;
  liveInclinePct: number;
  hrBpm: number;
  hrFresh: boolean;
}

interface HrSample1Hz {
  sec: number;
  atMs: number;
  hr: number;
}

function trimmedMean(values: readonly number[], trimFrac = 0.1): number {
  const n = values.length;
  if (n === 0) return 0;
  if (n <= 4) {
    let s = 0;
    for (let i = 0; i < n; i++) s += values[i];
    return s / n;
  }
  const sorted = [...values].sort((a, b) => a - b);
  const k = Math.floor(n * trimFrac);
  let s = 0;
  let count = 0;
  for (let i = k; i < n - k; i++) {
    s += sorted[i];
    count++;
  }
  return count > 0 ? s / count : sorted[Math.floor(n / 2)];
}

function fmtMmSs(sec: number): string {
  const s = Math.max(0, Math.ceil(sec));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

/**
 * Pure, deterministic HR-to-Incline closed-loop controller for Horizon T101 Smart Treadmill.
 * Designed for 30–120 min hands-off TV Zone 2 rucks & incline walks:
 * - 60s 10%-trimmed mean HR + 30s slope damping (immune to strap noise & chasing)
 * - 3:30 warm-up UP guard + early safety DOWN after 60s
 * - Multi-minute directional settle cooldowns with anti-hunting reversal hysteresis
 * - Escape hatches: strap loss, belt stop/restart, physical console override, manual phone holds, grade caps
 */
export class HrInclineController {
  private cfg: HrInclineConfig;
  private commandedInclinePct: number;
  private minUsedInclinePct: number;
  private maxUsedInclinePct: number;

  private lastTickMs = 0;
  private beltMovingSec = 0;
  private beltHasMoved = false;
  private beltStoppedSec = 0;
  private beltWasStopped = false;
  private beltRestartConfirmSec = 0;
  private wasPhaseEligible = false;
  /** Slow thermal/deck-flex IMU bias tracker (clamped ±1.5%, tau 180s) preventing false console overrides over 1–2h sessions. */
  private imuBiasPct = 0;

  private readonly hrBuf: HrSample1Hz[] = [];
  private dwellLowSec = 0;
  private dwellHighSec = 0;
  private dwellUrgentSec = 0;
  private overrideDwellSec = 0;

  private upReadyAtMs = 0;
  private downReadyAtMs = 0;
  private urgentDownReadyAtMs = 0;
  private manualHoldUntilMs = 0;
  private manualHoldReason: 'incline' | 'speed' | null = null;
  private resumeSettleUntilMs = 0;
  private motorSettleUntilMs = 0;

  private overrideActive = false;
  private pendingNudge: { targetPct: number; deltaPct: number; reason: HrNudgeReason; avgHr: number; issuedAtMs: number } | null = null;
  private lastNudge: HrInclineNudgeEvent | null = null;
  private nudgeCount = 0;
  private lastStatus: HrInclineStatus;

  constructor(initialConfig: Partial<HrInclineConfig> = {}, initialInclinePct = 5.0) {
    this.cfg = {
      ...DEFAULT_HR_INCLINE_CONFIG,
      ...initialConfig,
    };
    const cleanBand = clampHrBand(this.cfg.minBpm, this.cfg.maxBpm);
    this.cfg.minBpm = cleanBand.minBpm;
    this.cfg.maxBpm = cleanBand.maxBpm;
    this.cfg.minInclinePct = clampHrInclinePct(this.cfg.minInclinePct);
    this.cfg.maxInclinePct = Math.max(this.cfg.minInclinePct, clampHrInclinePct(this.cfg.maxInclinePct));

    this.commandedInclinePct = clampHrInclinePct(initialInclinePct);
    this.minUsedInclinePct = this.commandedInclinePct;
    this.maxUsedInclinePct = this.commandedInclinePct;
    this.lastStatus = this.buildStatus({
      state: this.cfg.enabled ? 'standby' : 'off',
      avgHr60: null,
      slope: null,
      holdRemainingSec: 0,
      dwellProgressPct: 0,
      standbyLabel: 'READY',
    });
  }

  get config(): Readonly<HrInclineConfig> {
    return this.cfg;
  }

  get status(): HrInclineStatus {
    return this.lastStatus;
  }

  get commandedIncline(): number {
    return this.commandedInclinePct;
  }

  /** Reset session runtime state (call on fresh workout start). */
  resetSession(initialInclinePct: number, liveInclinePct = 0, nowMs = Date.now()): void {
    this.commandedInclinePct = clampHrInclinePct(initialInclinePct);
    this.minUsedInclinePct = this.commandedInclinePct;
    this.maxUsedInclinePct = this.commandedInclinePct;
    this.lastTickMs = nowMs;
    this.beltMovingSec = 0;
    this.beltHasMoved = false;
    this.beltStoppedSec = 0;
    this.beltWasStopped = false;
    this.beltRestartConfirmSec = 0;
    this.wasPhaseEligible = false;
    this.imuBiasPct = 0;
    this.hrBuf.length = 0;
    this.dwellLowSec = 0;
    this.dwellHighSec = 0;
    this.dwellUrgentSec = 0;
    this.overrideDwellSec = 0;
    this.upReadyAtMs = 0;
    this.downReadyAtMs = 0;
    this.urgentDownReadyAtMs = 0;
    this.manualHoldUntilMs = 0;
    this.manualHoldReason = null;
    this.resumeSettleUntilMs = 0;
    this.overrideActive = false;
    this.pendingNudge = null;
    this.lastNudge = null;
    this.nudgeCount = 0;
    this.armMotorSettle(initialInclinePct, liveInclinePct, nowMs);
    this.lastStatus = this.buildStatus({
      state: this.cfg.enabled ? 'standby' : 'off',
      avgHr60: null,
      slope: null,
      holdRemainingSec: 0,
      dwellProgressPct: 0,
      standbyLabel: 'READY',
    });
  }

  /** Restore live state after a crash/reload recovery. */
  hydrateRecovered(opts: {
    enabled: boolean;
    minBpm: number;
    maxBpm: number;
    minInclinePct: number;
    maxInclinePct: number;
    liveInclinePct: number;
    nudges?: number;
    elapsedSec?: number;
    nowMs?: number;
  }): void {
    const nowMs = opts.nowMs ?? Date.now();
    this.updateConfig({
      enabled: opts.enabled,
      minBpm: opts.minBpm,
      maxBpm: opts.maxBpm,
      minInclinePct: opts.minInclinePct,
      maxInclinePct: opts.maxInclinePct,
    }, nowMs);
    this.commandedInclinePct = clampHrInclinePct(opts.liveInclinePct);
    this.minUsedInclinePct = this.commandedInclinePct;
    this.maxUsedInclinePct = this.commandedInclinePct;
    this.nudgeCount = Math.max(0, Math.round(opts.nudges ?? 0));
    this.beltMovingSec = Math.max(0, opts.elapsedSec ?? 0);
    this.beltHasMoved = false;
    this.beltStoppedSec = 0;
    this.beltWasStopped = false;
    this.beltRestartConfirmSec = 0;
    this.wasPhaseEligible = false;
    this.imuBiasPct = 0;
    this.hrBuf.length = 0;
    this.dwellLowSec = 0;
    this.dwellHighSec = 0;
    this.dwellUrgentSec = 0;
    this.overrideDwellSec = 0;
    this.overrideActive = false;
    this.pendingNudge = null;
    this.resumeSettleUntilMs = nowMs + this.cfg.resumeSettleSec * 1000;
    this.armMotorSettle(this.commandedInclinePct, 0, nowMs);
    this.lastStatus = this.buildStatus({
      state: this.cfg.enabled ? 'standby' : 'off',
      avgHr60: null,
      slope: null,
      holdRemainingSec: 0,
      dwellProgressPct: 0,
      standbyLabel: 'PAUSED',
    });
  }

  /** Live configuration update (toggle ON/OFF, edit HR band, edit incline caps). */
  updateConfig(patch: Partial<HrInclineConfig>, nowMs = Date.now()): void {
    const wasEnabled = this.cfg.enabled;
    this.cfg = { ...this.cfg, ...patch };
    const band = clampHrBand(
      this.cfg.minBpm,
      this.cfg.maxBpm,
      patch.maxBpm !== undefined && patch.minBpm === undefined ? 'max' : 'min',
    );
    this.cfg.minBpm = band.minBpm;
    this.cfg.maxBpm = band.maxBpm;
    this.cfg.minInclinePct = clampHrInclinePct(this.cfg.minInclinePct);
    this.cfg.maxInclinePct = Math.max(this.cfg.minInclinePct, clampHrInclinePct(this.cfg.maxInclinePct));

    if (!this.cfg.enabled) {
      this.dwellLowSec = 0;
      this.dwellHighSec = 0;
      this.dwellUrgentSec = 0;
      this.overrideDwellSec = 0;
      this.overrideActive = false;
      this.pendingNudge = null;
      this.manualHoldUntilMs = 0;
      this.manualHoldReason = null;
    } else if (!wasEnabled) {
      // Freshly enabled mid-workout: clear override & give a clean 20s settle without resetting warm-up if already moving.
      this.overrideActive = false;
      this.overrideDwellSec = 0;
      this.dwellLowSec = 0;
      this.dwellHighSec = 0;
      this.dwellUrgentSec = 0;
      this.pendingNudge = null;
      this.motorSettleUntilMs = Math.max(this.motorSettleUntilMs, nowMs + 25_000);
    }
    this.refreshStatusPreservingState();
  }

  /** Call whenever an initial or segment-transition incline command is sent to Upper Master. */
  notifyCommandedIncline(
    targetInclinePct: number,
    liveInclinePct: number,
    nowMs = Date.now(),
    opts: { trackUsage?: boolean; resetUsageIfIdle?: boolean } = {},
  ): void {
    const clean = clampHrInclinePct(targetInclinePct);
    this.commandedInclinePct = clean;
    if (opts.resetUsageIfIdle && this.nudgeCount === 0) {
      this.minUsedInclinePct = clean;
      this.maxUsedInclinePct = clean;
    } else if (opts.trackUsage !== false) {
      this.minUsedInclinePct = Math.min(this.minUsedInclinePct, clean);
      this.maxUsedInclinePct = Math.max(this.maxUsedInclinePct, clean);
    }
    this.overrideDwellSec = 0;
    this.armMotorSettle(clean, liveInclinePct, nowMs);
    this.refreshStatusPreservingState();
  }

  /** Call when the user taps incline +/- on the phone cockpit. */
  notifyManualIncline(newInclinePct: number, liveInclinePct: number, nowMs = Date.now()): void {
    const clean = clampHrInclinePct(newInclinePct);
    this.commandedInclinePct = clean;
    this.minUsedInclinePct = Math.min(this.minUsedInclinePct, clean);
    this.maxUsedInclinePct = Math.max(this.maxUsedInclinePct, clean);
    // If user explicitly pushed past current session cap on phone, expand cap so HR Auto doesn't snap it back.
    if (clean < this.cfg.minInclinePct) this.cfg.minInclinePct = clean;
    if (clean > this.cfg.maxInclinePct) this.cfg.maxInclinePct = clean;
    this.pendingNudge = null;
    this.overrideActive = false;
    this.overrideDwellSec = 0;
    this.dwellLowSec = 0;
    this.dwellHighSec = 0;
    this.dwellUrgentSec = 0;
    this.manualHoldUntilMs = nowMs + this.cfg.manualInclineHoldSec * 1000;
    this.manualHoldReason = 'incline';
    this.armMotorSettle(clean, liveInclinePct, nowMs);
    this.lastStatus = this.buildStatus({
      state: this.cfg.enabled ? 'manual_hold' : 'off',
      avgHr60: this.lastStatus.avgHr60,
      slope: this.lastStatus.slopeBpmPerMin,
      holdRemainingSec: this.cfg.enabled ? Math.ceil(this.cfg.manualInclineHoldSec) : 0,
      dwellProgressPct: 0,
    });
  }

  /** Call when the user taps speed +/- on the phone cockpit. */
  notifyManualSpeed(nowMs = Date.now()): void {
    if (!this.cfg.enabled) return;
    this.dwellLowSec = 0;
    this.dwellHighSec = 0;
    this.dwellUrgentSec = 0;
    const holdUntil = nowMs + this.cfg.manualSpeedHoldSec * 1000;
    if (holdUntil > this.manualHoldUntilMs) {
      this.manualHoldUntilMs = holdUntil;
      this.manualHoldReason = 'speed';
    }
    this.lastStatus = this.buildStatus({
      state: this.overrideActive ? 'manual_override' : 'manual_hold',
      avgHr60: this.lastStatus.avgHr60,
      slope: this.lastStatus.slopeBpmPerMin,
      holdRemainingSec: Math.max(0, Math.ceil((this.manualHoldUntilMs - nowMs) / 1000)),
      dwellProgressPct: 0,
    });
  }

  onPause(nowMs = Date.now()): void {
    this.lastTickMs = nowMs;
    this.wasPhaseEligible = false;
    this.pendingNudge = null;
    this.dwellLowSec = 0;
    this.dwellHighSec = 0;
    this.dwellUrgentSec = 0;
    this.overrideDwellSec = 0;
    this.lastStatus = this.buildStatus({
      state: this.cfg.enabled ? 'standby' : 'off',
      avgHr60: this.lastStatus.avgHr60,
      slope: this.lastStatus.slopeBpmPerMin,
      holdRemainingSec: 0,
      dwellProgressPct: 0,
      standbyLabel: 'PAUSED',
    });
  }

  onResume(liveInclinePct: number, nowMs = Date.now()): void {
    this.lastTickMs = nowMs;
    this.wasPhaseEligible = false;
    this.hrBuf.length = 0;
    this.pendingNudge = null;
    this.dwellLowSec = 0;
    this.dwellHighSec = 0;
    this.dwellUrgentSec = 0;
    this.overrideDwellSec = 0;
    this.beltHasMoved = false;
    this.beltStoppedSec = 0;
    this.beltWasStopped = false;
    this.beltRestartConfirmSec = 0;
    this.resumeSettleUntilMs = nowMs + this.cfg.resumeSettleSec * 1000;
    this.armMotorSettle(this.commandedInclinePct, liveInclinePct, nowMs);
    this.lastStatus = this.buildStatus({
      state: !this.cfg.enabled ? 'off' : this.overrideActive ? 'manual_override' : 'settling',
      avgHr60: null,
      slope: null,
      holdRemainingSec: this.cfg.enabled && !this.overrideActive ? Math.ceil(this.cfg.resumeSettleSec) : 0,
      dwellProgressPct: 0,
    });
  }

  /** Re-arms HR Auto after a physical console override, anchored cleanly to the deck's current grade. */
  resumeFromOverride(currentPhysicalInclinePct: number, nowMs = Date.now()): number {
    const snapped = clampHrInclinePct(currentPhysicalInclinePct);
    this.commandedInclinePct = snapped;
    this.minUsedInclinePct = Math.min(this.minUsedInclinePct, snapped);
    this.maxUsedInclinePct = Math.max(this.maxUsedInclinePct, snapped);
    if (snapped < this.cfg.minInclinePct) this.cfg.minInclinePct = snapped;
    if (snapped > this.cfg.maxInclinePct) this.cfg.maxInclinePct = snapped;
    this.overrideActive = false;
    this.overrideDwellSec = 0;
    this.imuBiasPct = 0;
    this.dwellLowSec = 0;
    this.dwellHighSec = 0;
    this.dwellUrgentSec = 0;
    this.pendingNudge = null;
    this.manualHoldUntilMs = 0;
    this.manualHoldReason = null;
    // Brief 45s settle after re-arming so it reads fresh HR before making its first move
    this.upReadyAtMs = Math.max(this.upReadyAtMs, nowMs + 45_000);
    this.downReadyAtMs = Math.max(this.downReadyAtMs, nowMs + 30_000);
    this.motorSettleUntilMs = nowMs + 30_000;
    this.lastStatus = this.buildStatus({
      state: this.cfg.enabled ? 'settling' : 'off',
      avgHr60: this.lastStatus.avgHr60,
      slope: this.lastStatus.slopeBpmPerMin,
      holdRemainingSec: this.cfg.enabled ? 45 : 0,
      dwellProgressPct: 0,
    });
    return snapped;
  }

  /** Must be called after the outbound `/api/target` HTTP call succeeds for a `nudge` action. */
  confirmNudgeApplied(appliedInclinePct: number, nowMs = Date.now()): void {
    const prev = this.commandedInclinePct;
    const next = clampHrInclinePct(appliedInclinePct);
    const pending = this.pendingNudge;
    const delta = Number((next - prev).toFixed(1));
    const reason: HrNudgeReason = pending?.reason ?? (delta >= 0 ? 'low' : 'high');
    const avgHr = pending?.avgHr ?? (this.lastStatus.avgHr60 ?? 0);

    this.pendingNudge = null;
    this.manualHoldUntilMs = 0;
    this.manualHoldReason = null;
    this.commandedInclinePct = next;
    this.minUsedInclinePct = Math.min(this.minUsedInclinePct, next);
    this.maxUsedInclinePct = Math.max(this.maxUsedInclinePct, next);
    this.dwellLowSec = 0;
    this.dwellHighSec = 0;
    this.dwellUrgentSec = 0;
    this.overrideDwellSec = 0;
    this.lastNudge = { atMs: nowMs, fromPct: prev, toPct: next, deltaPct: delta, avgHr: Math.round(avgHr), reason };
    this.nudgeCount++;

    if (delta > 0) {
      this.upReadyAtMs = nowMs + this.cfg.cooldownUpSec * 1000;
      this.downReadyAtMs = nowMs + this.cfg.cooldownReverseDownSec * 1000;
      this.urgentDownReadyAtMs = nowMs + this.cfg.cooldownUrgentDownSec * 1000;
    } else if (delta < 0) {
      this.downReadyAtMs = nowMs + this.cfg.cooldownDownSec * 1000;
      this.upReadyAtMs = nowMs + this.cfg.cooldownReverseUpSec * 1000;
      this.urgentDownReadyAtMs = nowMs + this.cfg.cooldownUrgentDownSec * 1000;
    }
    this.armMotorSettle(next, prev, nowMs);
    this.lastStatus = this.buildStatus({
      state: this.cfg.enabled ? 'settling' : 'off',
      avgHr60: this.lastStatus.avgHr60,
      slope: this.lastStatus.slopeBpmPerMin,
      holdRemainingSec: this.activeSettleRemSec(nowMs),
      dwellProgressPct: 0,
    });
  }

  /** Must be called if the outbound `/api/target` HTTP call fails (preserves commandedInclinePct + retry backoff). */
  revertNudgeFailed(nowMs = Date.now()): void {
    this.pendingNudge = null;
    this.dwellLowSec = 0;
    this.dwellHighSec = 0;
    this.dwellUrgentSec = 0;
    const backoff = nowMs + this.cfg.failedRetryBackoffSec * 1000;
    this.upReadyAtMs = Math.max(this.upReadyAtMs, backoff);
    this.downReadyAtMs = Math.max(this.downReadyAtMs, backoff);
    this.urgentDownReadyAtMs = Math.max(this.urgentDownReadyAtMs, backoff);
    this.lastStatus = this.buildStatus({
      state: !this.cfg.enabled ? 'off' : this.overrideActive ? 'manual_override' : 'settling',
      avgHr60: this.lastStatus.avgHr60,
      slope: this.lastStatus.slopeBpmPerMin,
      holdRemainingSec: this.cfg.enabled && !this.overrideActive ? Math.ceil(this.cfg.failedRetryBackoffSec) : 0,
      dwellProgressPct: 0,
    });
  }

  /** Core periodic tick (safe at 1 Hz, 4 Hz, or 10 Hz — internally normalizes HR to 1 Hz). */
  tick(inp: HrInclineTickInput): { action: HrInclineAction; status: HrInclineStatus } {
    const { nowMs, running, phaseEligible, autoTreadOnline, targetPending = false, bikeFresh, liveMph, liveInclinePct, hrBpm, hrFresh } = inp;
    const dtSec = this.lastTickMs > 0 && nowMs > this.lastTickMs
      ? Math.min(2.0, (nowMs - this.lastTickMs) / 1000)
      : 0;
    this.lastTickMs = nowMs;

    // Clear stale in-flight lock if caller somehow dropped a promise
    if (this.pendingNudge && nowMs - this.pendingNudge.issuedAtMs > 10_000) {
      this.revertNudgeFailed(nowMs);
    }

    // Entering an eligible steady/run phase from Warm-Up / Rest / Pause: wipe stale standby HR & settle if already warmed up
    if (running && phaseEligible && !this.wasPhaseEligible) {
      this.wasPhaseEligible = true;
      this.hrBuf.length = 0;
      this.dwellLowSec = 0;
      this.dwellHighSec = 0;
      this.dwellUrgentSec = 0;
      this.overrideDwellSec = 0;
      if (this.beltMovingSec >= this.cfg.warmupSec) {
        this.resumeSettleUntilMs = Math.max(this.resumeSettleUntilMs, nowMs + this.cfg.resumeSettleSec * 1000);
      }
    } else if (!running || !phaseEligible) {
      this.wasPhaseEligible = false;
    }

    // 1 Hz HR sample buffer (always updated when running + valid so stats stay warm even on standby)
    const hrValid = hrFresh && Number.isFinite(hrBpm) && hrBpm >= 45 && hrBpm <= 215;
    if (running && hrValid) {
      const sec = Math.floor(nowMs / 1000);
      const last = this.hrBuf[this.hrBuf.length - 1];
      if (last && last.sec === sec) {
        last.atMs = nowMs;
        last.hr = hrBpm;
      } else {
        this.hrBuf.push({ sec, atMs: nowMs, hr: hrBpm });
      }
    }
    const cutoffMs = nowMs - this.cfg.avgWindowSec * 1000;
    while (this.hrBuf.length > 0 && this.hrBuf[0].atMs < cutoffMs) {
      this.hrBuf.shift();
    }

    const stats = this.computeHrStats(nowMs);
    const beltMoving = bikeFresh && Number.isFinite(liveMph) && liveMph >= 0.45;

    if (running && phaseEligible && beltMoving) {
      this.beltMovingSec += dtSec;
      this.beltHasMoved = true;
      this.beltStoppedSec = 0;
    }

    // Check 0: Disabled
    if (!this.cfg.enabled) {
      return this.finish({ type: 'none' }, {
        state: 'off', avgHr60: stats.avgHr60, slope: stats.slope, holdRemainingSec: 0, dwellProgressPct: 0,
      });
    }

    // Check 1: Not running or outside eligible steady/run phase (e.g. Warm-Up / Cool-Down / Rest)
    if (!running || !phaseEligible) {
      this.dwellLowSec = 0;
      this.dwellHighSec = 0;
      this.dwellUrgentSec = 0;
      this.overrideDwellSec = 0;
      return this.finish({ type: 'none' }, {
        state: 'standby',
        avgHr60: stats.avgHr60,
        slope: stats.slope,
        holdRemainingSec: 0,
        dwellProgressPct: 0,
        standbyLabel: inp.standbyLabel || (!running ? 'READY' : 'HOLD'),
      });
    }

    // Check 2: Paused by physical T101 console manual override
    if (this.overrideActive) {
      return this.finish({ type: 'none' }, {
        state: 'manual_override', avgHr60: stats.avgHr60, slope: stats.slope, holdRemainingSec: 0, dwellProgressPct: 0,
      });
    }

    // Check 3: Auto-Tread kill switch OFF or Upper Master offline (zero commands)
    if (!autoTreadOnline) {
      this.dwellLowSec = 0;
      this.dwellHighSec = 0;
      this.dwellUrgentSec = 0;
      this.overrideDwellSec = 0;
      return this.finish({ type: 'none' }, {
        state: 'auto_off', avgHr60: stats.avgHr60, slope: stats.slope, holdRemainingSec: 0, dwellProgressPct: 0,
      });
    }

    // Check 4: Belt stopped / stepped off treadmill (Escape Hatch)
    if (!beltMoving) {
      this.beltRestartConfirmSec = 0;
      this.beltStoppedSec += dtSec;
      this.dwellLowSec = 0;
      this.dwellHighSec = 0;
      this.dwellUrgentSec = 0;
      this.overrideDwellSec = 0;
      if (this.beltStoppedSec >= 3.0) {
        if (this.beltHasMoved && !this.beltWasStopped) {
          this.beltWasStopped = true;
          this.hrBuf.length = 0;
        }
        return this.finish({ type: 'none' }, {
          state: 'belt_stopped', avgHr60: null, slope: null, holdRemainingSec: 0, dwellProgressPct: 0,
        });
      }
      // Brief < 3s speed hiccup: hold quietly without wiping buffer yet (never fabricate IN ZONE when HR is missing)
      return this.finish({ type: 'none' }, {
        state: !hrValid ? 'no_hr' : (this.beltMovingSec < this.cfg.warmupSec ? 'warmup' : 'in_zone'),
        avgHr60: stats.avgHr60,
        slope: stats.slope,
        holdRemainingSec: !hrValid ? 0 : Math.max(0, Math.ceil(this.cfg.warmupSec - this.beltMovingSec)),
        dwellProgressPct: 0,
      });
    }

    // Belt restarted after a mid-workout stop: re-sync Upper Master cleanly after 2s moving & apply re-settle hold
    if (this.beltWasStopped) {
      this.beltRestartConfirmSec += dtSec;
      if (this.beltRestartConfirmSec >= 2.0) {
        this.beltWasStopped = false;
        this.beltRestartConfirmSec = 0;
        this.resumeSettleUntilMs = Math.max(this.resumeSettleUntilMs, nowMs + this.cfg.resumeSettleSec * 1000);
        this.armMotorSettle(this.commandedInclinePct, liveInclinePct, nowMs);
        // If TreadmillDeckSession already owns a pending/in-flight belt-start target, don't issue a duplicate /api/target!
        return this.finish(
          targetPending ? { type: 'none' } : { type: 'belt_restart_resync', inclinePct: this.commandedInclinePct },
          {
            state: 'settling',
            avgHr60: stats.avgHr60,
            slope: stats.slope,
            holdRemainingSec: Math.ceil(this.cfg.resumeSettleSec),
            dwellProgressPct: 0,
          },
        );
      }
      return this.finish({ type: 'none' }, {
        state: 'belt_stopped', avgHr60: stats.avgHr60, slope: stats.slope, holdRemainingSec: 0, dwellProgressPct: 0,
      });
    }

    // Check 5: Physical T101 Console Override Detector (after lift motor + IMU filter have settled)
    // Uses a slow thermal/deck-flex bias tracker (±1.5% clamp, tau=180s) so 1–2h motor-bay heating
    // never false-trips override while a sudden physical console tap (>= 1.3% step) still triggers in 15s.
    if (nowMs >= this.motorSettleUntilMs && !this.pendingNudge && !targetPending && Number.isFinite(liveInclinePct)) {
      const rawErr = liveInclinePct - this.commandedInclinePct;
      const residual = rawErr - this.imuBiasPct;
      if (Math.abs(residual) >= this.cfg.consoleOverrideDeltaPct) {
        this.overrideDwellSec += dtSec;
        if (this.overrideDwellSec >= this.cfg.consoleOverrideDwellSec) {
          const snapped = clampHrInclinePct(liveInclinePct);
          this.overrideActive = true;
          this.overrideDwellSec = 0;
          this.imuBiasPct = 0;
          this.commandedInclinePct = snapped;
          this.dwellLowSec = 0;
          this.dwellHighSec = 0;
          this.dwellUrgentSec = 0;
          return this.finish(
            { type: 'console_override', physicalInclinePct: snapped },
            { state: 'manual_override', avgHr60: stats.avgHr60, slope: stats.slope, holdRemainingSec: 0, dwellProgressPct: 0 },
          );
        }
      } else {
        this.overrideDwellSec = 0;
        if (dtSec > 0 && Math.abs(residual) <= 1.0) {
          const alpha = Math.min(0.2, dtSec / 180);
          this.imuBiasPct = Math.max(-1.5, Math.min(1.5, this.imuBiasPct + alpha * residual));
        }
      }
    } else {
      this.overrideDwellSec = 0;
    }

    // Wait while an initial belt-start target is still pending on Upper Master
    if (targetPending) {
      this.dwellLowSec = 0;
      this.dwellHighSec = 0;
      this.dwellUrgentSec = 0;
      return this.finish({ type: 'none' }, {
        state: this.beltMovingSec < this.cfg.warmupSec ? 'warmup' : 'settling',
        avgHr60: stats.avgHr60,
        slope: stats.slope,
        holdRemainingSec: this.beltMovingSec < this.cfg.warmupSec ? Math.max(0, Math.ceil(this.cfg.warmupSec - this.beltMovingSec)) : 0,
        dwellProgressPct: 0,
      });
    }

    // Check 6: Missing, stale, or insufficient Polar H10 HR (Escape Hatch — never blindly climb)
    if (!hrValid || stats.avgHr60 == null) {
      this.dwellLowSec = 0;
      this.dwellHighSec = 0;
      this.dwellUrgentSec = 0;
      return this.finish({ type: 'none' }, {
        state: 'no_hr', avgHr60: stats.avgHr60, slope: stats.slope, holdRemainingSec: 0, dwellProgressPct: 0,
      });
    }

    // Wait while an outbound nudge HTTP call is still in flight
    if (this.pendingNudge) {
      return this.finish({ type: 'none' }, {
        state: 'settling', avgHr60: stats.avgHr60, slope: stats.slope, holdRemainingSec: 0, dwellProgressPct: 0,
      });
    }

    const avgHr = stats.avgHr60;
    const slope = stats.slope;
    const hardCapBpm = Math.max(this.cfg.maxBpm + this.cfg.urgentHighDeltaBpm, Math.round(this.cfg.athleteHrMax * 0.85));
    const isHardCap = avgHr >= hardCapBpm;
    const isUrgentHigh = avgHr >= this.cfg.maxBpm + this.cfg.urgentHighDeltaBpm || isHardCap;
    const inWarmup = this.beltMovingSec < this.cfg.warmupSec;
    const warmupRemSec = Math.max(0, Math.ceil(this.cfg.warmupSec - this.beltMovingSec));

    // Check 7: Explicit phone manual hold (unless hard safety ceiling tripped)
    if (nowMs < this.manualHoldUntilMs && !isHardCap) {
      this.dwellLowSec = 0;
      this.dwellHighSec = 0;
      this.dwellUrgentSec = 0;
      return this.finish({ type: 'none' }, {
        state: 'manual_hold',
        avgHr60: avgHr,
        slope,
        holdRemainingSec: Math.ceil((this.manualHoldUntilMs - nowMs) / 1000),
        dwellProgressPct: 0,
      });
    }

    // Check 8: Inside target deadband [minBpm, maxBpm] -> DO NOTHING!
    if (avgHr >= this.cfg.minBpm && avgHr <= this.cfg.maxBpm) {
      this.dwellLowSec = 0;
      this.dwellHighSec = 0;
      this.dwellUrgentSec = 0;
      if (inWarmup) {
        return this.finish({ type: 'none' }, {
          state: 'warmup', avgHr60: avgHr, slope, holdRemainingSec: warmupRemSec, dwellProgressPct: 0,
        });
      }
      const settleRem = this.activeSettleRemSec(nowMs);
      return this.finish({ type: 'none' }, {
        state: settleRem > 0 ? 'settling' : 'in_zone',
        avgHr60: avgHr,
        slope,
        holdRemainingSec: settleRem,
        dwellProgressPct: 0,
      });
    }

    // Check 9: ABOVE CEILING (avgHr > maxBpm)
    if (avgHr > this.cfg.maxBpm) {
      this.dwellLowSec = 0;
      if (this.commandedInclinePct <= this.cfg.minInclinePct) {
        this.dwellHighSec = 0;
        this.dwellUrgentSec = 0;
        return this.finish({ type: 'none' }, {
          state: 'at_min', avgHr60: avgHr, slope, holdRemainingSec: 0, dwellProgressPct: 0,
        });
      }

      // During warm-up, only allow early safety DOWN after earlyDownSec (60s) and >= maxBpm + 3
      if (inWarmup && (this.beltMovingSec < this.cfg.earlyDownSec || avgHr < this.cfg.maxBpm + 3)) {
        this.dwellHighSec = 0;
        this.dwellUrgentSec = 0;
        return this.finish({ type: 'none' }, {
          state: 'warmup', avgHr60: avgHr, slope, holdRemainingSec: warmupRemSec, dwellProgressPct: 0,
        });
      }

      if (isUrgentHigh) {
        if (nowMs < this.urgentDownReadyAtMs) {
          this.dwellUrgentSec = 0;
          return this.finish({ type: 'none' }, {
            state: 'settling',
            avgHr60: avgHr,
            slope,
            holdRemainingSec: Math.ceil((this.urgentDownReadyAtMs - nowMs) / 1000),
            dwellProgressPct: 0,
          });
        }
        this.dwellUrgentSec += dtSec;
        this.dwellHighSec += dtSec;
        if (this.dwellUrgentSec >= this.cfg.dwellUrgentDownSec || (this.dwellHighSec >= this.cfg.dwellDownSec && nowMs >= this.downReadyAtMs)) {
          const step = this.commandedInclinePct - 1.0 >= this.cfg.minInclinePct ? -1.0 : -HR_INCLINE_STEP;
          const nextInc = Math.max(this.cfg.minInclinePct, clampHrInclinePct(this.commandedInclinePct + step));
          const reason: HrNudgeReason = isHardCap ? 'hard_cap' : 'urgent_high';
          return this.emitNudge(nextInc, reason, avgHr, slope, nowMs);
        }
        const remUrg = Math.max(0, this.cfg.dwellUrgentDownSec - this.dwellUrgentSec);
        const remNorm = nowMs >= this.downReadyAtMs ? Math.max(0, this.cfg.dwellDownSec - this.dwellHighSec) : remUrg;
        const remSec = Math.min(remUrg, remNorm);
        return this.finish({ type: 'none' }, {
          state: 'monitoring',
          avgHr60: avgHr,
          slope,
          holdRemainingSec: Math.ceil(remSec),
          dwellProgressPct: Math.min(100, Math.max(
            (this.dwellUrgentSec / Math.max(1, this.cfg.dwellUrgentDownSec)) * 100,
            (this.dwellHighSec / Math.max(1, this.cfg.dwellDownSec)) * 100,
          )),
          monitorDir: 'down',
        });
      }

      // Normal high (maxBpm < avgHr < maxBpm + urgentHighDeltaBpm)
      this.dwellUrgentSec = 0;
      if (nowMs < this.downReadyAtMs) {
        this.dwellHighSec = 0;
        return this.finish({ type: 'none' }, {
          state: 'settling',
          avgHr60: avgHr,
          slope,
          holdRemainingSec: Math.ceil((this.downReadyAtMs - nowMs) / 1000),
          dwellProgressPct: 0,
        });
      }
      // Slope guard: if HR is already falling fast back into zone, wait instead of over-dropping
      if (slope != null && slope <= this.cfg.fallingSlopeGuard) {
        return this.finish({ type: 'none' }, {
          state: 'monitoring',
          avgHr60: avgHr,
          slope,
          holdRemainingSec: 0,
          dwellProgressPct: Math.min(99, (this.dwellHighSec / Math.max(1, this.cfg.dwellDownSec)) * 100),
          monitorDir: 'falling_wait',
        });
      }
      this.dwellHighSec += dtSec;
      if (this.dwellHighSec >= this.cfg.dwellDownSec) {
        const nextInc = Math.max(this.cfg.minInclinePct, clampHrInclinePct(this.commandedInclinePct - HR_INCLINE_STEP));
        return this.emitNudge(nextInc, 'high', avgHr, slope, nowMs);
      }
      return this.finish({ type: 'none' }, {
        state: 'monitoring',
        avgHr60: avgHr,
        slope,
        holdRemainingSec: Math.ceil(this.cfg.dwellDownSec - this.dwellHighSec),
        dwellProgressPct: Math.min(100, (this.dwellHighSec / Math.max(1, this.cfg.dwellDownSec)) * 100),
        monitorDir: 'down',
      });
    }

    // Check 10: BELOW FLOOR (avgHr < minBpm)
    this.dwellHighSec = 0;
    this.dwellUrgentSec = 0;
    if (inWarmup) {
      this.dwellLowSec = 0;
      return this.finish({ type: 'none' }, {
        state: 'warmup', avgHr60: avgHr, slope, holdRemainingSec: warmupRemSec, dwellProgressPct: 0,
      });
    }
    if (nowMs < this.resumeSettleUntilMs) {
      this.dwellLowSec = 0;
      return this.finish({ type: 'none' }, {
        state: 'settling',
        avgHr60: avgHr,
        slope,
        holdRemainingSec: Math.ceil((this.resumeSettleUntilMs - nowMs) / 1000),
        dwellProgressPct: 0,
      });
    }
    if (this.commandedInclinePct >= this.cfg.maxInclinePct) {
      this.dwellLowSec = 0;
      return this.finish({ type: 'none' }, {
        state: 'at_max', avgHr60: avgHr, slope, holdRemainingSec: 0, dwellProgressPct: 0,
      });
    }
    if (nowMs < this.upReadyAtMs) {
      this.dwellLowSec = 0;
      return this.finish({ type: 'none' }, {
        state: 'settling',
        avgHr60: avgHr,
        slope,
        holdRemainingSec: Math.ceil((this.upReadyAtMs - nowMs) / 1000),
        dwellProgressPct: 0,
      });
    }
    // Slope guard: if HR is already climbing toward target band, hold off instead of stacking incline
    if (slope != null && slope >= this.cfg.risingSlopeGuard) {
      return this.finish({ type: 'none' }, {
        state: 'monitoring',
        avgHr60: avgHr,
        slope,
        holdRemainingSec: 0,
        dwellProgressPct: Math.min(99, (this.dwellLowSec / Math.max(1, this.cfg.dwellUpSec)) * 100),
        monitorDir: 'rising_wait',
      });
    }

    this.dwellLowSec += dtSec;
    if (this.dwellLowSec >= this.cfg.dwellUpSec) {
      const farLow = avgHr <= this.cfg.minBpm - this.cfg.farLowDeltaBpm
        && (slope == null || slope <= 1.0)
        && this.commandedInclinePct + 1.0 <= this.cfg.maxInclinePct;
      const step = farLow ? 1.0 : HR_INCLINE_STEP;
      const nextInc = Math.min(this.cfg.maxInclinePct, clampHrInclinePct(this.commandedInclinePct + step));
      return this.emitNudge(nextInc, farLow ? 'far_low' : 'low', avgHr, slope, nowMs);
    }
    return this.finish({ type: 'none' }, {
      state: 'monitoring',
      avgHr60: avgHr,
      slope,
      holdRemainingSec: Math.ceil(this.cfg.dwellUpSec - this.dwellLowSec),
      dwellProgressPct: Math.min(100, (this.dwellLowSec / Math.max(1, this.cfg.dwellUpSec)) * 100),
      monitorDir: 'up',
    });
  }

  private emitNudge(
    nextInclinePct: number,
    reason: HrNudgeReason,
    avgHr: number,
    slope: number | null,
    nowMs: number,
  ): { action: HrInclineAction; status: HrInclineStatus } {
    const deltaPct = Number((nextInclinePct - this.commandedInclinePct).toFixed(1));
    if (deltaPct === 0) {
      return this.finish({ type: 'none' }, {
        state: nextInclinePct >= this.cfg.maxInclinePct ? 'at_max' : 'at_min',
        avgHr60: avgHr,
        slope,
        holdRemainingSec: 0,
        dwellProgressPct: 0,
      });
    }
    this.pendingNudge = { targetPct: nextInclinePct, deltaPct, reason, avgHr, issuedAtMs: nowMs };
    return this.finish(
      { type: 'nudge', nextInclinePct, deltaPct, reason, avgHr },
      { state: 'settling', avgHr60: avgHr, slope, holdRemainingSec: 0, dwellProgressPct: 100 },
    );
  }

  private refreshStatusPreservingState(): void {
    const prev = this.lastStatus;
    const standbyLbl = prev.state === 'standby'
      ? (prev.pillText.startsWith('READY') ? 'READY' : prev.pillText.replace(/^HOLD · /, ''))
      : undefined;
    this.lastStatus = this.buildStatus({
      state: this.cfg.enabled ? (this.overrideActive ? 'manual_override' : prev.state === 'off' ? 'standby' : prev.state) : 'off',
      avgHr60: prev.avgHr60,
      slope: prev.slopeBpmPerMin,
      holdRemainingSec: prev.holdRemainingSec,
      dwellProgressPct: prev.dwellProgressPct,
      ...(standbyLbl ? { standbyLabel: standbyLbl } : {}),
    });
  }

  private armMotorSettle(targetInc: number, fromInc: number, nowMs: number): void {
    const delta = Math.abs(targetInc - (Number.isFinite(fromInc) ? fromInc : 0));
    const settleSec = Math.max(40, Math.round(delta * 5 + 20));
    this.motorSettleUntilMs = Math.max(this.motorSettleUntilMs, nowMs + settleSec * 1000);
  }

  private activeSettleRemSec(nowMs: number): number {
    const maxAt = Math.max(this.upReadyAtMs, this.downReadyAtMs, this.resumeSettleUntilMs);
    return maxAt > nowMs ? Math.ceil((maxAt - nowMs) / 1000) : 0;
  }

  private computeHrStats(nowMs: number): { avgHr60: number | null; slope: number | null } {
    if (this.hrBuf.length < this.cfg.minValidSamples) {
      return { avgHr60: null, slope: null };
    }
    const all = this.hrBuf.map((x) => x.hr);
    const avgHr60 = Number(trimmedMean(all, 0.1).toFixed(1));
    const midMs = nowMs - (this.cfg.avgWindowSec * 500);
    const prior: number[] = [];
    const recent: number[] = [];
    for (const pt of this.hrBuf) {
      if (pt.atMs < midMs) prior.push(pt.hr);
      else recent.push(pt.hr);
    }
    let slope: number | null = null;
    if (prior.length >= 10 && recent.length >= 10) {
      const halfMin = Math.max(0.25, this.cfg.avgWindowSec / 120);
      slope = Number(((trimmedMean(recent, 0.1) - trimmedMean(prior, 0.1)) / halfMin).toFixed(2));
    }
    return { avgHr60, slope };
  }

  private finish(
    action: HrInclineAction,
    view: {
      state: HrInclineState;
      avgHr60: number | null;
      slope: number | null;
      holdRemainingSec: number;
      dwellProgressPct: number;
      standbyLabel?: string;
      monitorDir?: 'up' | 'down' | 'rising_wait' | 'falling_wait';
    },
  ): { action: HrInclineAction; status: HrInclineStatus } {
    this.lastStatus = this.buildStatus(view);
    return { action, status: this.lastStatus };
  }

  private buildStatus(view: {
    state: HrInclineState;
    avgHr60: number | null;
    slope: number | null;
    holdRemainingSec: number;
    dwellProgressPct: number;
    standbyLabel?: string;
    monitorDir?: 'up' | 'down' | 'rising_wait' | 'falling_wait';
  }): HrInclineStatus {
    const band = `${this.cfg.minBpm}–${this.cfg.maxBpm}`;
    const incStr = `${this.commandedInclinePct.toFixed(1)}%`;
    let pillText = 'OFF · TAP';
    let pillTone: HrInclineStatus['pillTone'] = 'idle';
    let detailText = 'Manual incline — tap to let SmartTread hold your HR band.';
    let wallboardLabel = `HR AUTO ${band}`;
    let wallboardTone: HrInclineStatus['wallboardTone'] = 'info';

    switch (view.state) {
      case 'off':
        pillText = 'OFF · TAP';
        pillTone = 'idle';
        detailText = 'Off — holds fixed grade.';
        wallboardLabel = '';
        break;
      case 'standby': {
        const lbl = view.standbyLabel || 'HOLD';
        pillText = lbl === 'READY' ? `READY · ${incStr}` : `HOLD · ${lbl}`;
        pillTone = 'idle';
        detailText = lbl === 'READY'
          ? `Armed for ${band} bpm (starts at ${incStr}, ${this.cfg.minInclinePct.toFixed(1)}–${this.cfg.maxInclinePct.toFixed(1)}% cap).`
          : `Standing by during ${lbl.toLowerCase()} — engages automatically on steady work.`;
        wallboardLabel = `HR AUTO ${band} · ${lbl}`;
        wallboardTone = 'info';
        break;
      }
      case 'auto_off':
        pillText = 'AUTO OFF';
        pillTone = 'warn';
        detailText = 'Auto-Tread is OFF or Upper Master is offline — holding manual grade.';
        wallboardLabel = `HR AUTO · MANUAL`;
        wallboardTone = 'warn';
        break;
      case 'belt_stopped':
        pillText = 'BELT STOPPED';
        pillTone = 'warn';
        detailText = 'Waiting for treadmill belt to move (>= 0.5 mph).';
        wallboardLabel = `HR AUTO · BELT STOPPED`;
        wallboardTone = 'warn';
        break;
      case 'no_hr':
        pillText = this.hrBuf.length > 0 ? `SYNC HR (${this.hrBuf.length}s)` : 'NO STRAP';
        pillTone = 'warn';
        detailText = this.hrBuf.length > 0
          ? `Building 60s HR average (${this.hrBuf.length}/${this.cfg.minValidSamples}s) — holding ${incStr}.`
          : `Polar H10 signal missing — holding ${incStr} safely.`;
        wallboardLabel = this.hrBuf.length > 0 ? `HR AUTO · SYNCING` : `HR AUTO · NO STRAP`;
        wallboardTone = 'warn';
        break;
      case 'warmup':
        pillText = `WU ${fmtMmSs(view.holdRemainingSec)}`;
        pillTone = 'info';
        detailText = `Warm-up settle (${fmtMmSs(view.holdRemainingSec)} left) — holding ${incStr} while HR climbs.`;
        wallboardLabel = `HR AUTO ${band} · WU ${fmtMmSs(view.holdRemainingSec)}`;
        wallboardTone = 'info';
        break;
      case 'in_zone':
        pillText = `IN ZONE ✓`;
        pillTone = 'ok';
        detailText = `60s avg ${view.avgHr60 != null ? Math.round(view.avgHr60) : '--'} bpm inside ${band} — holding ${incStr}.`;
        wallboardLabel = `HR AUTO ${band} · IN ZONE`;
        wallboardTone = 'ok';
        break;
      case 'monitoring':
        if (view.monitorDir === 'rising_wait') {
          pillText = 'HR RISING';
          pillTone = 'info';
          detailText = `HR climbing (+${view.slope?.toFixed(1) ?? '0'}/m) toward ${band} — waiting before nudging.`;
          wallboardLabel = `HR AUTO ${band} · RISING`;
          wallboardTone = 'info';
        } else if (view.monitorDir === 'falling_wait') {
          pillText = 'HR FALLING';
          pillTone = 'info';
          detailText = `HR dropping (${view.slope?.toFixed(1) ?? '0'}/m) back into ${band} — holding ${incStr}.`;
          wallboardLabel = `HR AUTO ${band} · FALLING`;
          wallboardTone = 'info';
        } else if (view.monitorDir === 'down') {
          pillText = `EASE ${fmtMmSs(view.holdRemainingSec)}`;
          pillTone = 'warn';
          detailText = `60s avg ${view.avgHr60 != null ? Math.round(view.avgHr60) : '--'} bpm > ${this.cfg.maxBpm} — easing grade in ${view.holdRemainingSec}s.`;
          wallboardLabel = `HR AUTO ${band} · EASING`;
          wallboardTone = 'warn';
        } else {
          pillText = `NUDGE ${fmtMmSs(view.holdRemainingSec)}`;
          pillTone = 'info';
          detailText = `60s avg ${view.avgHr60 != null ? Math.round(view.avgHr60) : '--'} bpm < ${this.cfg.minBpm} — adding grade in ${view.holdRemainingSec}s.`;
          wallboardLabel = `HR AUTO ${band} · BUILDING`;
          wallboardTone = 'info';
        }
        break;
      case 'settling': {
        const dir = this.lastNudge ? (this.lastNudge.deltaPct > 0 ? '↑' : '↓') : '';
        const rem = view.holdRemainingSec > 0 ? ` · ${fmtMmSs(view.holdRemainingSec)}` : '';
        pillText = dir ? `${dir}${incStr}${rem}` : `SETTLE${rem}`;
        pillTone = 'info';
        detailText = this.lastNudge
          ? `Adjusted to ${incStr} (${this.lastNudge.deltaPct > 0 ? '+' : ''}${this.lastNudge.deltaPct.toFixed(1)}%) — letting HR settle${view.holdRemainingSec > 0 ? ` (${fmtMmSs(view.holdRemainingSec)})` : ''}.`
          : `Letting HR settle at ${incStr}${view.holdRemainingSec > 0 ? ` (${fmtMmSs(view.holdRemainingSec)})` : ''}.`;
        wallboardLabel = dir ? `HR AUTO ${band} · ${dir}${incStr}` : `HR AUTO ${band} · SETTLING`;
        wallboardTone = 'info';
        break;
      }
      case 'manual_hold':
        pillText = `HOLD ${fmtMmSs(view.holdRemainingSec)}`;
        pillTone = 'info';
        detailText = this.manualHoldReason === 'speed'
          ? `Speed changed — letting HR settle (${fmtMmSs(view.holdRemainingSec)}) before adjusting grade.`
          : `Manual grade edit — holding ${incStr} for ${fmtMmSs(view.holdRemainingSec)}.`;
        wallboardLabel = `HR AUTO · HOLD ${fmtMmSs(view.holdRemainingSec)}`;
        wallboardTone = 'info';
        break;
      case 'manual_override':
        pillText = 'PAUSED · TAP';
        pillTone = 'warn';
        detailText = `Console incline changed to ${incStr} — HR Auto paused. Tap to resume.`;
        wallboardLabel = `HR AUTO · PAUSED (CONSOLE)`;
        wallboardTone = 'warn';
        break;
      case 'at_max':
        pillText = `MAX ${this.cfg.maxInclinePct.toFixed(1)}%`;
        pillTone = 'warn';
        detailText = `At max incline cap (${this.cfg.maxInclinePct.toFixed(1)}%) with HR < ${this.cfg.minBpm} — raise speed or cap if desired.`;
        wallboardLabel = `HR AUTO · AT MAX ${this.cfg.maxInclinePct.toFixed(1)}%`;
        wallboardTone = 'warn';
        break;
      case 'at_min':
        pillText = `MIN ${this.cfg.minInclinePct.toFixed(1)}%`;
        pillTone = 'warn';
        detailText = `At min incline cap (${this.cfg.minInclinePct.toFixed(1)}%) with HR > ${this.cfg.maxBpm} — ease belt speed slightly.`;
        wallboardLabel = `HR AUTO · AT MIN ${this.cfg.minInclinePct.toFixed(1)}%`;
        wallboardTone = 'warn';
        break;
    }

    return {
      state: view.state,
      enabled: this.cfg.enabled,
      active: this.cfg.enabled && view.state !== 'off',
      minBpm: this.cfg.minBpm,
      maxBpm: this.cfg.maxBpm,
      minInclinePct: this.cfg.minInclinePct,
      maxInclinePct: this.cfg.maxInclinePct,
      commandedInclinePct: this.commandedInclinePct,
      avgHr60: view.avgHr60,
      slopeBpmPerMin: view.slope,
      validHrCount: this.hrBuf.length,
      holdRemainingSec: view.holdRemainingSec,
      dwellProgressPct: Math.round(view.dwellProgressPct),
      lastNudge: this.lastNudge,
      nudgeCount: this.nudgeCount,
      minUsedInclinePct: this.minUsedInclinePct,
      maxUsedInclinePct: this.maxUsedInclinePct,
      pillText,
      pillTone,
      detailText,
      wallboardLabel,
      wallboardTone,
    };
  }
}

/** Concise Intervals.icu / summary note for sessions that ran HR Auto-Incline. */
export function formatHrAutoSummaryNote(st: HrInclineStatus, forceInclude = false): string {
  if (!st.enabled && !forceInclude) return '';
  const band = `${st.minBpm}–${st.maxBpm} bpm`;
  const range = st.minUsedInclinePct === st.maxUsedInclinePct
    ? `${st.minUsedInclinePct.toFixed(1)}%`
    : `${st.minUsedInclinePct.toFixed(1)}–${st.maxUsedInclinePct.toFixed(1)}%`;
  const nudgeTxt = st.nudgeCount === 1 ? '1 nudge' : `${st.nudgeCount} nudges`;
  return `HR Auto-Incline ${band} (${nudgeTxt} · ${range})`;
}
