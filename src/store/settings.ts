import { Emitter } from '../emitter';
import type { MetroMode } from '../domain/pacer';
import {
  DEFAULT_HR_INCLINE_PREFS, sanitizeHrInclinePrefs, type HrInclinePrefs,
} from '../domain/hrIncline';
import {
  DEFAULT_FREESTYLE_TREAD_PREFS, sanitizeFreestyleTreadPrefs, type FreestyleTreadPrefs,
} from '../domain/treadmillCockpit';
import type { RunSourceMode } from '../types';
import type { RecoveryMode } from '../domain/gate';
import {
  PHASE_KINDS, clampEdgeDuration, clampTreadIncline, isEdgeDurationPhase, isPrimaryPhase,
  registerCustomPrograms, sanitizeCustomPrograms,
  type PhaseSetpointOverride, type Program, type ProgramPhaseOverrides,
} from '../domain/programs';
import {
  applyPlanOverrides, defaultQueueState, planById, registerCustomPlans, sanitizeCustomPlans,
  type PlanStepOverride, type QueueState, type RollingPlan,
} from '../domain/plan';
import type { CustomVoiceAliases, VoiceAliasSlot } from '../lifts/voiceParser';
import { DEFAULT_HR_MAX } from '../ui/hr';

export interface Settings {
  /** Intervals.icu athlete id (not a secret). */
  athleteId: string;
  /** Intervals.icu API key. Stored per-device in localStorage & DriveSync backup; never baked into the APK. */
  apiKey: string;
  /** Threshold power (W) used to scale AirBike Z2/Z5 targets (% FTP). */
  ftp: number;
  /** Automatically update `ftp` whenever Intervals.icu models a new eFTP. */
  ftpAutoSync: boolean;
  /** Last modeled eFTP reported by Intervals.icu (`sportSettings.mmp_model.ftp`). */
  intervalsEftp: number | null;
  /** Last manual FTP configured on Intervals.icu (`sportSettings.indoor_ftp` / `ftp`). */
  intervalsSetFtp: number | null;
  hrMax: number;
  /** Body profile for HR-based strength calories (Keytel). Synced from the Intervals.icu profile; never committed. */
  sex: 'M' | 'F';
  weightKg: number | null;
  /** Date (`YYYY-MM-DD`) of the latest smart-scale wellness weight synced from Intervals.icu. */
  weightDate: string | null;
  /** ISO date (YYYY-MM-DD). */
  birthDate: string | null;
  /** "gated": recoveries last until HR is back at the target (floor + ceiling apply); "timed": plain timers. */
  recoveryMode: RecoveryMode;
  /** Recovered once HR is at or below this % of HRmax. */
  recoveryHrPct: number;
  /** AirBike program order (ids). Programs not listed follow in library order. */
  programOrder: string[];
  /** Hidden AirBike programs; null = never customised (library defaults). */
  programHidden: string[] | null;
  /** Spin Bike program order (ids). Programs not listed follow in library order. */
  spinProgramOrder: string[];
  /** Hidden Spin Bike programs; null = never customised (library defaults). */
  spinProgramHidden: string[] | null;
  /** Treadmill program order (ids). Programs not listed follow in library order. */
  treadmillProgramOrder: string[];
  /** Hidden Treadmill programs; null = never customised (library defaults). */
  treadmillProgramHidden: string[] | null;
  /** Direct per-program work targets (whole RPM for AirBike, watts for Spin ERG, mph for Treadmill). */
  programTargets: Record<string, number>;
  /** Per-program phase overrides (warm-up/rest/float/cool-down targets, treadmill grades, warm-up/cool-down durations). */
  programPhaseOverrides: Record<string, ProgramPhaseOverrides>;
  metroEnabled: boolean;
  metroMode: MetroMode;
  metroLead: number;
  metroTail: number;
  metroAutoMute: boolean;
  metroVolume: number;
  chime: boolean;
  haptics: boolean;
  /** Seconds of averaging on the cadence bar + cue text ('0' = raw). Stored as a string by the segmented control. */
  needleSmooth: '0' | '1' | '2' | '3';
  /** Preferred weekly off-day (`0` = Sun .. `6` = Sat, `null` = None). Skipped when projecting future plan dates. */
  restDay: number | null;
  /** Push live wallboard to OptiPlex & auto-wake 32" Fire TV via ADB on workout start. */
  wallboardRelayEnabled: boolean;
  /** Wallboard set-row clip indicator: compact colored camera icon vs live video preview window. */
  wallboardClipStyle: 'icon' | 'preview';
  /** Foreground-only hands-free voice command listener ("armory ..."). */
  voiceEnabled: boolean;
  /** OptiPlex Room Mic (Anker PowerConf S330 via :8766 SSE) during active Strength workouts on home Wi-Fi. */
  voiceRoomEnabled: boolean;
  /** Passive dual-mic A/B benchmark mode (runs Room + Phone mics simultaneously during workouts with 4.5s execution dedup). */
  voiceAbCompare: boolean;
  voiceWakeWord: string;
  /** Last Room Mic wake word auto-synced from OptiPlex (preserved offline). */
  voiceRoomWakeWord: string;
  /** Last Room Mic wake engine auto-synced from OptiPlex ('openwakeword' | 'whisper' | ''). */
  voiceRoomWakeEngine: '' | 'openwakeword' | 'whisper';
  /** Speak short confirmation readbacks ("For 10, got it" / "Didn't catch that") after voice commands. */
  voiceReadback: boolean;
  /** How logged strength sets confirm: fast +10% voice readback vs crisp commit chime only. */
  voiceSetCommitMode: 'voice' | 'chime';
  /** User-added phrase aliases keyed by command action slot. */
  voiceCustomAliases: CustomVoiceAliases;
  /** OptiPlex Gym Camera LAN DVR integration (probes silently; hidden off home Wi-Fi). */
  gymCamEnabled: boolean;
  gymCamUrl: string;
  /** Permanent Google Drive URL for the live-updated Armory Cam multi-view preview screenshot. */
  gymCamPreviewUrl: string;
  /** Epoch ms when the Drive Armory Cam preview screenshot was last refreshed by OptiPlex. */
  gymCamPreviewUpdatedMs: number | null;
  gymCamAutoPr: boolean;
  /** Automatically clip just-finished unarmed sets on check-off according to per-exercise TrackPolicy. */
  gymCamAutoClipUnarmed: boolean;
  /** Persistent Buddy Mode lock: avoids motion-based Auto camera fallbacks across workouts. */
  gymCamBuddyMode: boolean;
  /** Current position in the rolling training queue. */
  queue: QueueState;
  /** Remote Coach Patch feed URL (GitHub raw JSON — zero secrets, zero-APK programming & target sync). */
  coachSyncUrl: string;
  /** Patch IDs already applied once on this device so local phone edits are never overwritten later. */
  appliedCoachPatches: string[];
  /** Epoch ms of last successful coach-patch check. */
  coachSyncLastMs: number | null;
  /** Declarative per-step overrides applied on top of the active RollingPlan without rebuilding the APK. */
  planStepOverrides: Record<number, PlanStepOverride>;
  /** Custom cardio programs pushed via remote coach-patch.json (merged into programById / equipment pickers). */
  customPrograms: Program[];
  /** Custom rolling training plans (e.g. Phase 2 Tough Ruck, Phase 3 Tri) pushed via remote coach-patch.json. */
  customPlans: RollingPlan[];
  /** Automatically check for and download newer Armory Fit APKs from GitHub Releases on startup. */
  autoUpdateApk: boolean;
  /** Run telemetry source: Smart Treadmill (FTMS/T101), Manual Treadmill (prescribed pace), or Outdoor GPS. */
  runSource: RunSourceMode;
  /** Automatically drive Horizon T101 speed & incline via Upper Master (192.168.1.10) in Smart Tread mode. */
  autoTreadEnabled: boolean;
  /** LAN base URL for Horizon T101 Upper Master ESP32-S3 opto controller. */
  treadUpperUrl: string;
  /** Remembered Freestyle treadmill Run/Rest speed, incline, and rest timer preferences. */
  freestyleTread: FreestyleTreadPrefs;
  /** Shared HR-guided Auto-Incline target band & grade caps (Indoor Ruck & steady/freestyle Smart Tread). */
  hrInclinePrefs: HrInclinePrefs;
}

const KEY = 'armory.settings.v1';
export const DEFAULT_COACH_SYNC_URL = 'https://raw.githubusercontent.com/davefroriep/armory/main/config/coach-patch.json';
export const ROOM_VOICE_MIG_KEY = 'armory.mig.room_voice_default.v1';
export const TIMED_RECOVERY_MIG_KEY = 'armory.mig.timed_recovery_default.v1';
export const METRO_TIMING_MIG_KEY = 'armory.mig.metro_timing_3_10.v1';
const BAKED_PREVIEW_URL = ((import.meta.env as Record<string, string | undefined> | undefined)?.VITE_GYM_CAM_PREVIEW_URL ?? '').trim();

export const DEFAULTS: Settings = {
  athleteId: 'i758105',
  apiKey: '',
  ftp: 182,
  ftpAutoSync: false,
  intervalsEftp: null,
  intervalsSetFtp: null,
  hrMax: DEFAULT_HR_MAX,
  sex: 'M',
  weightKg: null,
  weightDate: null,
  birthDate: null,
  recoveryMode: 'timed',
  recoveryHrPct: 72,
  programOrder: [],
  programHidden: null,
  spinProgramOrder: [],
  spinProgramHidden: null,
  treadmillProgramOrder: [],
  treadmillProgramHidden: null,
  programTargets: {},
  programPhaseOverrides: {},
  metroEnabled: true,
  metroMode: 'transitions',
  metroLead: 3,
  metroTail: 10,
  metroAutoMute: false,
  metroVolume: 0.8,
  chime: true,
  haptics: true,
  needleSmooth: '2',
  restDay: 0,
  wallboardRelayEnabled: true,
  wallboardClipStyle: 'icon',
  voiceEnabled: false,
  voiceRoomEnabled: true,
  voiceAbCompare: false,
  voiceWakeWord: 'armory',
  voiceRoomWakeWord: '',
  voiceRoomWakeEngine: '',
  voiceReadback: true,
  voiceSetCommitMode: 'voice',
  voiceCustomAliases: {},
  gymCamEnabled: true,
  gymCamUrl: 'http://192.168.1.152:8766',
  gymCamPreviewUrl: BAKED_PREVIEW_URL,
  gymCamPreviewUpdatedMs: null,
  gymCamAutoPr: true,
  gymCamAutoClipUnarmed: false,
  gymCamBuddyMode: false,
  queue: defaultQueueState(),
  coachSyncUrl: DEFAULT_COACH_SYNC_URL,
  appliedCoachPatches: [],
  coachSyncLastMs: null,
  planStepOverrides: {},
  customPrograms: [],
  customPlans: [],
  autoUpdateApk: true,
  runSource: 'smart',
  autoTreadEnabled: true,
  treadUpperUrl: 'http://192.168.1.10',
  freestyleTread: { ...DEFAULT_FREESTYLE_TREAD_PREFS },
  hrInclinePrefs: { ...DEFAULT_HR_INCLINE_PREFS },
};

function sanitizeAliases(raw: unknown): CustomVoiceAliases {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {};
  const out: CustomVoiceAliases = {};
  for (const [k, v] of Object.entries(raw as Record<string, unknown>)) {
    if (!Array.isArray(v)) continue;
    const cleaned = v.map((x) => (typeof x === 'string' ? x.trim() : '')).filter(Boolean);
    if (cleaned.length) out[k as VoiceAliasSlot] = [...new Set(cleaned)];
  }
  return out;
}

export function migrateRoomVoiceDefault(
  settings: Settings,
  storage?: Pick<Storage, 'getItem' | 'setItem'> | null,
): { settings: Settings; migrated: boolean } {
  if (!storage) return { settings, migrated: false };
  try {
    if (storage.getItem(ROOM_VOICE_MIG_KEY)) return { settings, migrated: false };
    const next: Settings = {
      ...settings,
      voiceEnabled: false,
      voiceRoomEnabled: true,
    };
    storage.setItem(KEY, JSON.stringify(next));
    storage.setItem(ROOM_VOICE_MIG_KEY, '1');
    return { settings: next, migrated: true };
  } catch {
    return { settings, migrated: false };
  }
}

function sanitizeProgramTargets(raw: unknown): Record<string, number> {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {};
  const out: Record<string, number> = {};
  for (const [k, v] of Object.entries(raw as Record<string, unknown>)) {
    if (typeof v === 'number' && Number.isFinite(v) && v > 0) out[k] = Math.round(v * 10) / 10;
  }
  return out;
}

export function sanitizeProgramPhaseOverrides(raw: unknown): Record<string, ProgramPhaseOverrides> {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {};
  const out: Record<string, ProgramPhaseOverrides> = {};
  for (const [progId, phases] of Object.entries(raw as Record<string, unknown>)) {
    if (!phases || typeof phases !== 'object' || Array.isArray(phases)) continue;
    const progOut: ProgramPhaseOverrides = {};
    for (const kind of PHASE_KINDS) {
      const rec = (phases as Record<string, unknown>)[kind];
      if (!rec || typeof rec !== 'object' || Array.isArray(rec)) continue;
      const r = rec as Record<string, unknown>;
      const clean: PhaseSetpointOverride = {};
      if (!isPrimaryPhase(kind) && typeof r.target === 'number' && Number.isFinite(r.target) && r.target > 0) {
        clean.target = Math.round(r.target * 10) / 10;
      }
      if (typeof r.incline === 'number' && Number.isFinite(r.incline) && r.incline >= 0) {
        clean.incline = clampTreadIncline(r.incline);
      }
      if (isEdgeDurationPhase(kind) && typeof r.seconds === 'number' && Number.isFinite(r.seconds) && r.seconds > 0) {
        clean.seconds = clampEdgeDuration(r.seconds);
      }
      if (Object.keys(clean).length > 0) progOut[kind] = clean;
    }
    if (Object.keys(progOut).length > 0) out[progId] = progOut;
  }
  return out;
}

function sanitizeAppliedPatches(raw: unknown): string[] {
  if (!Array.isArray(raw)) return [];
  return [...new Set(raw.filter((x): x is string => typeof x === 'string' && x.trim().length > 0).map((x) => x.trim()))];
}

function sanitizePlanStepOverrides(raw: unknown): Record<number, PlanStepOverride> {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {};
  const out: Record<number, PlanStepOverride> = {};
  for (const [k, v] of Object.entries(raw as Record<string, unknown>)) {
    const idx = Number(k);
    if (!Number.isInteger(idx) || idx < 0 || !v || typeof v !== 'object') continue;
    const rec = v as Partial<PlanStepOverride>;
    if (!Array.isArray(rec.slots) || rec.slots.length === 0) continue;
    out[idx] = {
      ...(typeof rec.title === 'string' && rec.title.trim() ? { title: rec.title.trim() } : {}),
      ...(typeof rec.fixedDate === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(rec.fixedDate) ? { fixedDate: rec.fixedDate } : {}),
      slots: rec.slots,
    };
  }
  return out;
}

export function migrateTimedRecoveryDefault(
  settings: Settings,
  storage?: Pick<Storage, 'getItem' | 'setItem'> | null,
): { settings: Settings; migrated: boolean } {
  if (!storage) return { settings, migrated: false };
  try {
    if (storage.getItem(TIMED_RECOVERY_MIG_KEY)) return { settings, migrated: false };
    const next: Settings = {
      ...settings,
      recoveryMode: 'timed',
    };
    storage.setItem(KEY, JSON.stringify(next));
    storage.setItem(TIMED_RECOVERY_MIG_KEY, '1');
    return { settings: next, migrated: true };
  } catch {
    return { settings, migrated: false };
  }
}

export function migrateMetroTimingDefault(
  settings: Settings,
  storage?: Pick<Storage, 'getItem' | 'setItem'> | null,
): { settings: Settings; migrated: boolean } {
  if (!storage) return { settings, migrated: false };
  try {
    if (storage.getItem(METRO_TIMING_MIG_KEY)) return { settings, migrated: false };
    const next: Settings = {
      ...settings,
      metroLead: 3,
      metroTail: 10,
    };
    storage.setItem(KEY, JSON.stringify(next));
    storage.setItem(METRO_TIMING_MIG_KEY, '1');
    return { settings: next, migrated: true };
  } catch {
    return { settings, migrated: false };
  }
}

function load(): Settings {
  try {
    const parsed = JSON.parse(localStorage.getItem(KEY) ?? '{}') as Partial<Settings>;
    const defQ = defaultQueueState();
    const rawQ = parsed.queue && typeof parsed.queue === 'object' ? parsed.queue : undefined;
    const q: QueueState = rawQ
      ? {
          ...defQ,
          ...rawQ,
          scheduleLog: Array.isArray(rawQ.scheduleLog) ? rawQ.scheduleLog.slice(-500) : [],
        }
      : defQ;
    const base: Settings = {
      ...DEFAULTS,
      ...parsed,
      apiKey: typeof parsed.apiKey === 'string' && parsed.apiKey.trim() ? parsed.apiKey.trim() : DEFAULTS.apiKey,
      voiceRoomEnabled: typeof parsed.voiceRoomEnabled === 'boolean' ? parsed.voiceRoomEnabled : DEFAULTS.voiceRoomEnabled,
      voiceAbCompare: typeof parsed.voiceAbCompare === 'boolean' ? parsed.voiceAbCompare : DEFAULTS.voiceAbCompare,
      voiceRoomWakeWord: typeof parsed.voiceRoomWakeWord === 'string' ? parsed.voiceRoomWakeWord.trim().toLowerCase() : DEFAULTS.voiceRoomWakeWord,
      voiceRoomWakeEngine: parsed.voiceRoomWakeEngine === 'openwakeword' || parsed.voiceRoomWakeEngine === 'whisper'
        ? parsed.voiceRoomWakeEngine
        : DEFAULTS.voiceRoomWakeEngine,
      voiceReadback: typeof parsed.voiceReadback === 'boolean' ? parsed.voiceReadback : DEFAULTS.voiceReadback,
      voiceSetCommitMode: parsed.voiceSetCommitMode === 'chime' ? 'chime' : 'voice',
      gymCamBuddyMode: typeof parsed.gymCamBuddyMode === 'boolean' ? parsed.gymCamBuddyMode : DEFAULTS.gymCamBuddyMode,
      gymCamPreviewUrl: typeof parsed.gymCamPreviewUrl === 'string' && parsed.gymCamPreviewUrl.trim() ? parsed.gymCamPreviewUrl.trim() : DEFAULTS.gymCamPreviewUrl,
      gymCamPreviewUpdatedMs: typeof parsed.gymCamPreviewUpdatedMs === 'number' && Number.isFinite(parsed.gymCamPreviewUpdatedMs) ? parsed.gymCamPreviewUpdatedMs : null,
      voiceCustomAliases: sanitizeAliases(parsed.voiceCustomAliases),
      programTargets: sanitizeProgramTargets(parsed.programTargets),
      programPhaseOverrides: sanitizeProgramPhaseOverrides(parsed.programPhaseOverrides),
      queue: q,
      coachSyncUrl: typeof parsed.coachSyncUrl === 'string' && parsed.coachSyncUrl.trim() ? parsed.coachSyncUrl.trim() : DEFAULTS.coachSyncUrl,
      appliedCoachPatches: sanitizeAppliedPatches(parsed.appliedCoachPatches),
      coachSyncLastMs: typeof parsed.coachSyncLastMs === 'number' && Number.isFinite(parsed.coachSyncLastMs) ? parsed.coachSyncLastMs : null,
      planStepOverrides: sanitizePlanStepOverrides(parsed.planStepOverrides),
      customPrograms: sanitizeCustomPrograms(parsed.customPrograms),
      customPlans: sanitizeCustomPlans(parsed.customPlans),
      autoUpdateApk: typeof parsed.autoUpdateApk === 'boolean' ? parsed.autoUpdateApk : DEFAULTS.autoUpdateApk,
      runSource: parsed.runSource === 'manual' || parsed.runSource === 'gps' ? parsed.runSource : 'smart',
      autoTreadEnabled: typeof parsed.autoTreadEnabled === 'boolean' ? parsed.autoTreadEnabled : DEFAULTS.autoTreadEnabled,
      treadUpperUrl: typeof parsed.treadUpperUrl === 'string' && parsed.treadUpperUrl.trim() ? parsed.treadUpperUrl.trim().replace(/\/+$/, '') : DEFAULTS.treadUpperUrl,
      freestyleTread: sanitizeFreestyleTreadPrefs(parsed.freestyleTread),
      hrInclinePrefs: sanitizeHrInclinePrefs(parsed.hrInclinePrefs),
    };
    registerCustomPrograms(base.customPrograms);
    registerCustomPlans(base.customPlans);
    if (typeof localStorage === 'undefined') return base;
    const afterVoice = migrateRoomVoiceDefault(base, localStorage).settings;
    const afterRecovery = migrateTimedRecoveryDefault(afterVoice, localStorage).settings;
    return migrateMetroTimingDefault(afterRecovery, localStorage).settings;
  } catch {
    return { ...DEFAULTS, queue: defaultQueueState() };
  }
}

let current = load();
export const settingsChanged = new Emitter<Settings>();

export const getSettings = (): Settings => current;

/** Resolves the active RollingPlan with any remote Coach Patch step overrides applied. */
export function activePlan(planId?: string | null): RollingPlan {
  const s = current;
  return applyPlanOverrides(planById(planId ?? s.queue.planId), s.planStepOverrides);
}

export function updateSettings(patch: Partial<Settings>): Settings {
  current = { ...current, ...patch };
  if (patch.customPrograms !== undefined) registerCustomPrograms(current.customPrograms);
  if (patch.customPlans !== undefined) registerCustomPlans(current.customPlans);
  if (typeof localStorage !== 'undefined') localStorage.setItem(KEY, JSON.stringify(current));
  settingsChanged.emit(current);
  return current;
}
