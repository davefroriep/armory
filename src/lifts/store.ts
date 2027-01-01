import { Emitter } from '../emitter';
import { stripBarPathForBackup } from './analyticsSync';
import { idbAll, idbDelete, idbGet, idbPut, idbPutMany } from '../store/db';
import { computePRs, doneSessions, e1rm, exerciseSessions, previousPerformance, type PRHit } from './calc';
import { LIBRARY, LIBRARY_BY_ID } from './library';
import { DEFAULT_FALLBACK_CAM, buildExercise, defaultCamsForExercise, isSessionStarted, normalizeCamList, replaceRoutineExercise } from './logic';
import {
  PHASE1_EXERCISE_CAMS, PHASE1_ROUTINES, PHASE2_EXERCISE_CAMS, PHASE2_ROUTINES, SEED_EX_ROWS, matchRoutineByTitle,
} from './seed';
import { liftSettings, updateLiftSettings } from './settings';
import type { ExRow, Exercise, ExerciseRx, LiftSession, Routine, SessionEx, VideoMeta } from './types';

interface BlobRow {
  id: string;
  blob: Blob;
}
const BLOB_PREFIX = 'blob:';

export interface LiftBackup {
  app: 'armory-lifts';
  v: 1;
  exportedMs: number;
  sessions: LiftSession[];
  routines: Routine[];
  exercises: ExRow[];
  videos?: VideoMeta[];
}

/**
 * In-memory mirror of the lift tracker's IndexedDB stores with write-through persistence. A few hundred
 * sessions are tiny, so every screen reads synchronously from here and analytics need no queries.
 */
class LiftStore {
  readonly sessions = new Map<string, LiftSession>();
  readonly routines = new Map<string, Routine>();
  readonly rows = new Map<string, ExRow>();
  readonly videos = new Map<string, VideoMeta>();
  readonly changed = new Emitter();
  version = 0;
  readonly ready: Promise<void>;

  private exCache = new Map<string, Exercise | undefined>();
  private prCache: { v: number; m: Map<string, PRHit> } | null = null;
  private timers = new Map<string, ReturnType<typeof setTimeout>>();
  private deletedSessionIds = new Set<string>();

  constructor() {
    this.ready = typeof indexedDB !== 'undefined' ? this.load() : Promise.resolve();
    if (typeof window !== 'undefined' && typeof document !== 'undefined') {
      const flush = (): void => void this.flush();
      window.addEventListener('pagehide', flush);
      document.addEventListener('visibilitychange', () => { if (document.hidden) flush(); });
    }
  }

  private async load(): Promise<void> {
    const [s, r, x, v] = await Promise.all([
      idbAll<LiftSession>('lift_sessions'),
      idbAll<Routine>('lift_routines'),
      idbAll<ExRow>('lift_ex'),
      idbAll<VideoMeta | BlobRow>('lift_videos'),
    ]);
    s.forEach((e) => this.sessions.set(e.id, e));
    r.forEach((e) => this.routines.set(e.id, e));
    x.forEach((e) => this.rows.set(e.id, e));
    for (const e of v) {
      if (!e.id.startsWith(BLOB_PREFIX)) {
        const meta = e as VideoMeta;
        if (
          meta.durationSec != null
          && meta.durationSec > 0
          && meta.trimStartSec != null
          && meta.trimStartSec >= meta.durationSec - 0.5
        ) {
          delete meta.trimStartSec;
          delete meta.trimEndSec;
          void idbPut('lift_videos', meta);
        }
        this.videos.set(meta.id, meta);
      }
    }
    // Reclaim any legacy cached Gym-Cam blobs from Pixel IndexedDB (OptiPlex/Drive hold all MP4s).
    for (const e of v) {
      if (e.id.startsWith(BLOB_PREFIX)) {
        const meta = this.videos.get(e.id.slice(BLOB_PREFIX.length));
        if (meta?.source === 'gymcam') void idbDelete('lift_videos', e.id);
      }
    }

    const SEED_KEY = 'armory.lifts.seeded.v1';
    if (typeof localStorage !== 'undefined' && !localStorage.getItem(SEED_KEY)) {
      if (this.routines.size === 0) {
        const allSeedRoutines = [...PHASE1_ROUTINES, ...PHASE2_ROUTINES];
        allSeedRoutines.forEach((rt) => this.routines.set(rt.id, rt));
        await idbPutMany('lift_routines', allSeedRoutines);
      }
      for (const row of SEED_EX_ROWS) {
        if (!this.rows.has(row.id)) {
          this.rows.set(row.id, row);
          await idbPut('lift_ex', row);
        }
      }
      localStorage.setItem(SEED_KEY, '1');
    }

    const CLEAN_ROWS_KEY = 'armory.lifts.clean_timers_rows.v1';
    if (typeof localStorage !== 'undefined' && !localStorage.getItem(CLEAN_ROWS_KEY)) {
      for (const row of this.rows.values()) {
        if (row.restAuto != null) {
          delete row.restAuto;
          await idbPut('lift_ex', row);
        }
      }
      const actDirty = this.active;
      if (actDirty && actDirty.exs.some((se) => se.restAuto != null)) {
        actDirty.exs.forEach((se) => { delete se.restAuto; });
        await idbPut('lift_sessions', actDirty);
      }
      localStorage.setItem(CLEAN_ROWS_KEY, '1');
    }

    const STRIP_EX_NOTES_KEY = 'armory.lifts.strip_ex_notes.v1';
    if (typeof localStorage !== 'undefined' && !localStorage.getItem(STRIP_EX_NOTES_KEY)) {
      for (const row of this.rows.values()) {
        if (row.note != null) {
          delete row.note;
          await idbPut('lift_ex', row);
        }
      }
      const actNote = this.active;
      if (actNote && actNote.exs.some((se) => se.note != null)) {
        actNote.exs.forEach((se) => { delete se.note; });
        await idbPut('lift_sessions', actNote);
      }
      localStorage.setItem(STRIP_EX_NOTES_KEY, '1');
    }

    const SEED_RX_KEY = 'armory.lifts.seed_rx_phase1.v1';
    if (typeof localStorage !== 'undefined' && !localStorage.getItem(SEED_RX_KEY)) {
      const seedRxByEx = new Map<string, ExerciseRx>();
      const seedByRoutine = new Map<string, Map<string, ExerciseRx>>();
      for (const sr of PHASE1_ROUTINES) {
        const m = new Map<string, ExerciseRx>();
        for (const it of sr.items) {
          if (it.rx) {
            m.set(it.exId, it.rx);
            if (!seedRxByEx.has(it.exId)) seedRxByEx.set(it.exId, it.rx);
          }
        }
        seedByRoutine.set(sr.id, m);
      }
      for (const rt of this.routines.values()) {
        const rtMap = seedByRoutine.get(rt.id);
        let changed = false;
        for (const it of rt.items) {
          const rx = rtMap?.get(it.exId) ?? seedRxByEx.get(it.exId);
          if (!it.rx && rx) {
            it.rx = { ...rx };
            changed = true;
          }
        }
        if (changed) await idbPut('lift_routines', rt);
      }
      const actRx = this.active;
      if (actRx) {
        const rtMap = actRx.routineId ? seedByRoutine.get(actRx.routineId) : undefined;
        let actChanged = false;
        for (const se of actRx.exs) {
          const rx = rtMap?.get(se.exId) ?? seedRxByEx.get(se.exId);
          if (!se.rx && rx) {
            se.rx = { ...rx };
            actChanged = true;
          }
        }
        if (actChanged) await idbPut('lift_sessions', actRx);
      }
      localStorage.setItem(SEED_RX_KEY, '1');
    }

    const BOOSTCAMP_SEED_KEY = 'armory.lifts.boostcamp_seed.v1';
    if (typeof localStorage !== 'undefined' && !localStorage.getItem(BOOSTCAMP_SEED_KEY)) {
      const { buildBoostcampSessions } = await import('./boostcampSeed');
      const toInsert = buildBoostcampSessions().filter((bs) => !this.sessions.has(bs.id));
      if (toInsert.length) {
        for (const bs of toInsert) this.sessions.set(bs.id, bs);
        await idbPutMany('lift_sessions', toInsert);
      }
      localStorage.setItem(BOOSTCAMP_SEED_KEY, '1');
    }

    const MIG_CAMS_KEY = 'armory.lifts.mig_cams_smith_rdl.v1';
    if (typeof localStorage !== 'undefined' && !localStorage.getItem(MIG_CAMS_KEY)) {
      const mig = applyCamsAndSmithRdlMigration({
        routines: this.routines,
        rows: this.rows,
        activeSession: this.active,
        resolveEx: (id) => this.exercise(id),
        prevFor: (id) => this.previous(id),
        bestE1For: (id) => this.bestE1rm(id),
        unit: liftSettings().unit,
      });
      if (mig.changedRoutines.length) await idbPutMany('lift_routines', mig.changedRoutines);
      if (mig.changedRows.length) await idbPutMany('lift_ex', mig.changedRows);
      if (mig.activeChanged && this.active) await idbPut('lift_sessions', this.active);
      localStorage.setItem(MIG_CAMS_KEY, '1');
    }

    const MIG_SMITH_BSS_KEY = 'armory.lifts.mig_smith_bss.v1';
    if (typeof localStorage !== 'undefined' && !localStorage.getItem(MIG_SMITH_BSS_KEY)) {
      const migBss = applySmithBssMigration({
        routines: this.routines,
        rows: this.rows,
        sessions: this.sessions,
        videos: this.videos,
        activeSession: this.active,
        resolveEx: (id) => this.exercise(id),
        prevFor: (id) => this.previous(id),
        bestE1For: (id) => this.bestE1rm(id),
        unit: liftSettings().unit,
      });
      if (migBss.changedRoutines.length) await idbPutMany('lift_routines', migBss.changedRoutines);
      if (migBss.changedRows.length) await idbPutMany('lift_ex', migBss.changedRows);
      if (migBss.changedSessions.length) await idbPutMany('lift_sessions', migBss.changedSessions);
      if (migBss.changedVideos.length) await idbPutMany('lift_videos', migBss.changedVideos);
      if (migBss.activeChanged && this.active) await idbPut('lift_sessions', this.active);
      localStorage.setItem(MIG_SMITH_BSS_KEY, '1');
    }

    const MIG_RETIRE_SMITH_WIDE_KEY = 'armory.lifts.mig_retire_smith_wide.v1';
    if (typeof localStorage !== 'undefined' && !localStorage.getItem(MIG_RETIRE_SMITH_WIDE_KEY)) {
      const migSw = applyRetireSmithWideMigration({
        rows: this.rows,
        sessions: this.sessions,
        videos: this.videos,
        activeSession: this.active,
        resolveEx: (id) => this.exercise(id),
      });
      if (migSw.changedRows.length) await idbPutMany('lift_ex', migSw.changedRows);
      if (migSw.changedSessions.length) await idbPutMany('lift_sessions', migSw.changedSessions);
      if (migSw.activeChanged && this.active) await idbPut('lift_sessions', this.active);
      for (const vidId of migSw.deletedVideoIds) await idbDelete('lift_videos', vidId);
      localStorage.setItem(MIG_RETIRE_SMITH_WIDE_KEY, '1');
    }

    const MIG_PHASE2_KEY = 'armory.lifts.mig_phase2_toughruck.v1';
    if (typeof localStorage !== 'undefined' && !localStorage.getItem(MIG_PHASE2_KEY)) {
      const addedRoutines: Routine[] = [];
      for (const rt of PHASE2_ROUTINES) {
        if (!this.routines.has(rt.id)) {
          const clone: Routine = {
            ...rt,
            items: rt.items.map((it) => ({ ...it, ...(it.rx ? { rx: { ...it.rx } } : {}) })),
          };
          this.routines.set(clone.id, clone);
          addedRoutines.push(clone);
        }
      }
      if (addedRoutines.length) await idbPutMany('lift_routines', addedRoutines);

      const addedRows: ExRow[] = [];
      for (const [exId, cams] of Object.entries(PHASE2_EXERCISE_CAMS)) {
        const cur = this.rows.get(exId);
        if (!cur || !cur.cams?.length) {
          const nextRow: ExRow = { ...(cur ?? { id: exId }), cams: [...cams] };
          this.rows.set(exId, nextRow);
          addedRows.push(nextRow);
        }
      }
      if (addedRows.length) await idbPutMany('lift_ex', addedRows);
      localStorage.setItem(MIG_PHASE2_KEY, '1');
    }

    // One-time recovery (2026-11-30): "Lower 2" Bulgarian set 3 clips were cut on the OptiPlex but the
    // workout was ended before the phone received them. Re-attach both angles to that set.
    const MIG_RECOVER_KEY = 'armory.lifts.mig_recover_clip_20261130.v1';
    if (typeof localStorage !== 'undefined' && !localStorage.getItem(MIG_RECOVER_KEY)) {
      const sess = this.sessions.get('mx3yxidhty6ct');
      const tgtSet = sess?.exs.flatMap((se) => se.sets).find((st) => st.id === 'mx3yxidgre06c');
      if (sess && tgtSet) {
        if (!tgtSet.vids?.length) {
          const base = 'http://192.168.1.152:8766';
          const mk = (id: string, camera: string, file: string, bytes: number, createdAt: number, drive: string): VideoMeta => ({
            id,
            sessionId: sess.id,
            exId: 'bulgarian-split-squat',
            setId: tgtSet.id,
            ms: createdAt,
            mime: 'video/mp4',
            bytes,
            thumb: '',
            linkOnly: true,
            source: 'gymcam',
            camera,
            lanUrl: `${base}/clips/2026-11-30/${file}`,
            fileName: file,
            durationSec: 74,
            clipStartMs: 1796087873497,
            clipEndMs: 1796087947504,
            hasAudio: false,
            uri: `https://drive.google.com/file/d/${drive}/view`,
          });
          const recovered = [
            mk('rec-201753-smithcam', 'Smith Cam', 'Bulgarian_Split_Squat_201753_dc2309.mp4', 38828919, 1796088017529, '1bugb6iva9MaQLGY-MXS3g7oOoI3zrJvb'),
          ];
          for (const m of recovered) await this.addVideo(m);
          tgtSet.vids = recovered.map((m) => m.id);
          await idbPut('lift_sessions', sess);
        }
        localStorage.setItem(MIG_RECOVER_KEY, '1');
      }
    }
    // Discard any leftover unstarted preview session on cold start so scratch numbers never linger.
    const stale = this.active;
    if (stale && !isSessionStarted(stale)) {
      this.sessions.delete(stale.id);
      await idbDelete('lift_sessions', stale.id);
    }

    // Auto-heal an empty active workout launched from a planned day before routines were seeded.
    const act = this.active;
    if (act && act.exs.length === 0) {
      const rt = matchRoutineByTitle(act.name, this.sortedRoutines());
      if (rt) {
        act.routineId = rt.id;
        act.name = rt.name;
        const unit = liftSettings().unit;
        act.exs = rt.items.flatMap((it, i) => {
          const ex = this.exercise(it.exId);
          return ex
            ? [buildExercise(it.exId, it.sets, this.previous(it.exId), !!it.ss, i, { rx: it.rx, ex, base1RmKg: this.bestE1rm(it.exId), unit })]
            : [];
        });
        if (act.exs.length) delete act.exs[act.exs.length - 1].ss;
        await idbPut('lift_sessions', act);
      }
    }

    this.touch(false);
  }

  private touch(emit = true): void {
    this.version++;
    this.exCache.clear();
    if (emit) this.changed.emit();
  }

  // ---------- exercises ----------
  exercise(id: string): Exercise | undefined {
    if (this.exCache.has(id)) return this.exCache.get(id);
    const lib = LIBRARY_BY_ID.get(id);
    const row = this.rows.get(id);
    let ex: Exercise | undefined;
    if (lib) {
      const { haystack: _h, ...base } = lib;
      ex = row ? { ...base, ...pickDef(row) } : base;
    } else if (row?.custom && row.name) {
      ex = { id, name: row.name, type: row.type ?? 'weight', equip: row.equip ?? 'other', primary: row.primary ?? [], secondary: row.secondary ?? [], custom: true, archived: row.archived };
    }
    this.exCache.set(id, ex);
    return ex;
  }

  /** Never undefined: a deleted custom lift still renders in old history. */
  exOrStub = (id: string): Exercise => this.exercise(id) ?? { id, name: 'Removed exercise', type: 'weight', equip: 'other', primary: [], secondary: [] };

  /** Library + custom, alphabetical. */
  allExercises(includeArchived = false): Exercise[] {
    const out: Exercise[] = LIBRARY.map((l) => this.exercise(l.id)!);
    for (const r of this.rows.values()) if (r.custom) { const e = this.exercise(r.id); if (e && (includeArchived || !e.archived)) out.push(e); }
    return out.sort((a, b) => a.name.localeCompare(b.name));
  }

  row(id: string): ExRow | undefined {
    return this.rows.get(id);
  }

  async saveRow(row: ExRow): Promise<void> {
    this.rows.set(row.id, row);
    this.touch();
    await idbPut('lift_ex', row);
  }

  /** Toggle global default auto-rest and clear per-exercise / active-card overrides so all cards align cleanly. */
  async setMasterRestAuto(on: boolean): Promise<void> {
    updateLiftSettings({ restAuto: on });
    for (const row of this.rows.values()) {
      if (row.restAuto !== undefined) {
        const next = { ...row };
        delete next.restAuto;
        this.rows.set(next.id, next);
        await idbPut('lift_ex', next);
      }
    }
    const act = this.active;
    if (act) {
      let changed = false;
      for (const se of act.exs) {
        if (se.restAuto !== undefined) {
          delete se.restAuto;
          changed = true;
        }
      }
      if (changed) {
        this.saveSession(act);
        return;
      }
    }
    this.touch();
  }

  async createCustom(def: Omit<Exercise, 'id' | 'custom'> & { cams?: string[] }): Promise<Exercise> {
    const id = `c-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 5)}`;
    const cams = normalizeCamList(def.cams);
    const effCams = cams.length ? cams : defaultCamsForExercise({ id, name: def.name, equip: def.equip });
    const row: ExRow = { id, custom: true, ...def, cams: effCams };
    await this.saveRow(row);
    return this.exercise(id)!;
  }

  isUsed(exId: string): boolean {
    for (const s of this.sessions.values()) if (s.exs.some((e) => e.exId === exId)) return true;
    for (const r of this.routines.values()) if (r.items.some((i) => i.exId === exId)) return true;
    return false;
  }

  /** Custom lifts with history are archived (hidden from pickers); unused ones are removed. */
  async deleteCustom(id: string): Promise<void> {
    const row = this.rows.get(id);
    if (!row?.custom) return;
    let used = false;
    for (const s of this.sessions.values()) if (s.exs.some((e) => e.exId === id)) used = true;
    if (used) await this.saveRow({ ...row, archived: true });
    else {
      this.rows.delete(id);
      this.touch();
      await idbDelete('lift_ex', id);
    }
  }

  // ---------- sessions ----------
  /** Debounced write-through for the session being edited. */
  saveSession(s: LiftSession, immediate = false): void {
    if (this.deletedSessionIds.has(s.id)) return;
    this.sessions.set(s.id, s);
    this.touch();
    const old = this.timers.get(s.id);
    if (old) clearTimeout(old);
    if (immediate) { this.timers.delete(s.id); void idbPut('lift_sessions', s); return; }
    this.timers.set(s.id, setTimeout(() => {
      this.timers.delete(s.id);
      if (this.deletedSessionIds.has(s.id)) return;
      void idbPut('lift_sessions', this.sessions.get(s.id) ?? s);
    }, 300));
  }

  async flush(): Promise<void> {
    for (const [id, t] of this.timers) {
      clearTimeout(t);
      if (this.deletedSessionIds.has(id)) continue;
      const s = this.sessions.get(id);
      if (s) await idbPut('lift_sessions', s);
    }
    this.timers.clear();
  }

  async deleteSession(id: string): Promise<void> {
    this.deletedSessionIds.add(id);
    const t = this.timers.get(id);
    if (t) clearTimeout(t);
    this.timers.delete(id);
    this.sessions.delete(id);
    for (const v of [...this.videos.values()]) if (v.sessionId === id) await this.deleteVideo(v.id, false);
    this.touch();
    await idbDelete('lift_sessions', id);
  }

  /** Removes a now-empty synthetic session (e.g. after Vault clip re-tagging) without blacklisting its ID. */
  async pruneEmptySession(id: string): Promise<void> {
    const t = this.timers.get(id);
    if (t) clearTimeout(t);
    this.timers.delete(id);
    if (!this.sessions.delete(id)) return;
    this.touch();
    await idbDelete('lift_sessions', id);
  }

  /** Atomically commits a full analytics + Lifting Vault sync delta in batched IndexedDB writes with one UI repaint. */
  async applyAnalyticsSyncBatch(delta: {
    changedSessions: LiftSession[];
    addedVideos: VideoMeta[];
    updatedVideos: VideoMeta[];
    deletedSessionIds: string[];
  }): Promise<void> {
    const sessionsToPut: LiftSession[] = [];
    for (const s of delta.changedSessions) {
      if (this.deletedSessionIds.has(s.id)) continue;
      const t = this.timers.get(s.id);
      if (t) clearTimeout(t);
      this.timers.delete(s.id);
      this.sessions.set(s.id, s);
      sessionsToPut.push(s);
    }
    const videosToPut: VideoMeta[] = [...delta.addedVideos, ...delta.updatedVideos];
    for (const vm of videosToPut) {
      this.videos.set(vm.id, vm);
    }
    const deletedIds: string[] = [];
    for (const sid of delta.deletedSessionIds) {
      const t = this.timers.get(sid);
      if (t) clearTimeout(t);
      this.timers.delete(sid);
      if (this.sessions.delete(sid)) deletedIds.push(sid);
    }
    if (sessionsToPut.length || videosToPut.length || deletedIds.length) {
      this.touch();
    }
    if (sessionsToPut.length) await idbPutMany('lift_sessions', sessionsToPut);
    if (videosToPut.length) await idbPutMany('lift_videos', videosToPut);
    for (const sid of deletedIds) await idbDelete('lift_sessions', sid);
  }

  get active(): LiftSession | undefined {
    for (const s of this.sessions.values()) if (s.status === 'active') return s;
    return undefined;
  }

  finished(): LiftSession[] {
    return doneSessions(this.sessions.values());
  }

  previous(exId: string, beforeMs = Infinity, excludeId?: string): SessionEx | null {
    return previousPerformance(this.sessions.values(), exId, beforeMs, excludeId);
  }

  bestE1rm(exId: string): number | null {
    let best = 0;
    for (const { e } of exerciseSessions(this.finished(), exId)) {
      for (const s of e.sets) {
        if (!s.done || s.kind === 'w' || !(s.w && s.w > 0) || !(s.r && s.r >= 1)) continue;
        const val = e1rm(s.w, s.r);
        if (val != null && val > best) best = val;
      }
    }
    return best > 0 ? best : null;
  }

  prs(): Map<string, PRHit> {
    if (this.prCache?.v === this.version) return this.prCache.m;
    const m = computePRs(this.finished(), this.exOrStub);
    this.prCache = { v: this.version, m };
    return m;
  }

  // ---------- routines ----------
  sortedRoutines(): Routine[] {
    return [...this.routines.values()].sort((a, b) => a.order - b.order || a.createdMs - b.createdMs);
  }

  async saveRoutine(r: Routine): Promise<void> {
    this.routines.set(r.id, r);
    this.touch();
    await idbPut('lift_routines', r);
  }

  async deleteRoutine(id: string): Promise<void> {
    this.routines.delete(id);
    this.touch();
    await idbDelete('lift_routines', id);
  }

  /** Swap every routine's use of `from` for `to` ("everywhere"), dropping stale per-exercise `rx`. Returns routines touched. */
  async replaceEverywhere(from: string, to: string): Promise<number> {
    const changed = replaceRoutineExercise(this.routines.values(), from, to);
    if (!changed.length) return 0;
    changed.forEach((r) => this.routines.set(r.id, r));
    this.touch();
    await idbPutMany('lift_routines', changed);
    return changed.length;
  }

  // ---------- videos ----------
  async addVideo(meta: VideoMeta, blob?: Blob): Promise<void> {
    this.videos.set(meta.id, meta);
    this.touch();
    await idbPut('lift_videos', meta);
    if (blob) await idbPut('lift_videos', { id: BLOB_PREFIX + meta.id, blob } as BlobRow);
  }

  async saveVideoMeta(meta: VideoMeta): Promise<void> {
    this.videos.set(meta.id, meta);
    this.touch();
    await idbPut('lift_videos', meta);
  }

  async videoBlob(id: string): Promise<Blob | null> {
    const hit = await idbGet<BlobRow>('lift_videos', BLOB_PREFIX + id);
    return hit?.blob ?? null;
  }

  async deleteVideo(id: string, unlink = true): Promise<void> {
    const meta = this.videos.get(id);
    this.videos.delete(id);
    if (unlink && meta) {
      const s = this.sessions.get(meta.sessionId);
      if (s) {
        for (const e of s.exs) for (const set of e.sets) if (set.vids?.includes(id)) set.vids = set.vids.filter((v) => v !== id);
        this.saveSession(s, true);
      }
    }
    this.touch();
    await idbDelete('lift_videos', id);
    await idbDelete('lift_videos', BLOB_PREFIX + id);
  }

  videosForExercise(exId: string): VideoMeta[] {
    return [...this.videos.values()].filter((v) => v.exId === exId).sort((a, b) => b.ms - a.ms);
  }

  // ---------- backup ----------
  exportAll(): LiftBackup {
    return {
      app: 'armory-lifts', v: 1, exportedMs: Date.now(),
      sessions: [...this.sessions.values()],
      routines: [...this.routines.values()],
      exercises: [...this.rows.values()],
      videos: [...this.videos.values()].filter((v) => v.linkOnly || v.fileName || v.uri).map(stripBarPathForBackup),
    };
  }

  /** Merge a backup in cleanly without clobbering an active workout or a newer finished local session. */
  async importAll(b: LiftBackup): Promise<{ sessions: number; routines: number; exercises: number }> {
    if (b?.app !== 'armory-lifts' || !Array.isArray(b.sessions)) throw new Error('Not an Armory lift backup');
    const incoming = b.sessions.filter((s) => s?.id && Array.isArray(s.exs) && s.status !== 'active');
    const sessionsToWrite: LiftSession[] = [];
    for (const s of incoming) {
      const existing = this.sessions.get(s.id);
      if (existing) {
        if (existing.status === 'active') continue;
        const curTs = existing.endMs ?? existing.startMs;
        const incTs = s.endMs ?? s.startMs;
        if (existing.status === 'done' && curTs > incTs) continue;
      }
      sessionsToWrite.push(s);
    }
    const routines = (b.routines ?? []).filter((r) => r?.id && Array.isArray(r.items));
    const exercises = (b.exercises ?? []).filter((r) => r?.id);
    const videos = (b.videos ?? []).filter((v) => v?.id && v?.sessionId && v?.exId && v?.setId);
    sessionsToWrite.forEach((s) => this.sessions.set(s.id, s));
    routines.forEach((r) => this.routines.set(r.id, r));
    exercises.forEach((r) => this.rows.set(r.id, r));
    videos.forEach((v) => this.videos.set(v.id, v));
    this.touch();
    if (sessionsToWrite.length) await idbPutMany('lift_sessions', sessionsToWrite);
    await idbPutMany('lift_routines', routines);
    await idbPutMany('lift_ex', exercises);
    if (videos.length) await idbPutMany('lift_videos', videos);
    return { sessions: sessionsToWrite.length, routines: routines.length, exercises: exercises.length };
  }
}

export function applyCamsAndSmithRdlMigration(args: {
  routines: Map<string, Routine>;
  rows: Map<string, ExRow>;
  activeSession?: LiftSession | null;
  resolveEx: (id: string) => Exercise | undefined;
  prevFor: (id: string) => SessionEx | null;
  bestE1For: (id: string) => number | null;
  unit: 'lb' | 'kg';
}): { changedRoutines: Routine[]; changedRows: ExRow[]; activeChanged: boolean } {
  const changedRoutines: Routine[] = [];
  const changedRows: ExRow[] = [];
  const dirtyRowIds = new Set<string>();
  let activeChanged = false;

  for (const rt of args.routines.values()) {
    let dirty = false;
    for (const it of rt.items) {
      if (it.exId === 'romanian-deadlift') {
        it.exId = 'smith-machine-romanian-deadlift';
        dirty = true;
      }
    }
    if (dirty) changedRoutines.push(rt);
  }

  const act = args.activeSession;
  if (act && act.status === 'active') {
    for (let i = 0; i < act.exs.length; i++) {
      const se = act.exs[i];
      if (se.exId === 'romanian-deadlift' && !se.sets.some((st) => st.done)) {
        const nextEx = args.resolveEx('smith-machine-romanian-deadlift');
        const workCount = Math.max(1, se.sets.filter((st) => st.kind !== 'w').length);
        if (nextEx) {
          const rebuilt = buildExercise(
            'smith-machine-romanian-deadlift',
            workCount,
            args.prevFor('smith-machine-romanian-deadlift'),
            !!se.ss,
            se.slot ?? i,
            { rx: se.rx, ex: nextEx, base1RmKg: args.bestE1For('smith-machine-romanian-deadlift'), unit: args.unit },
          );
          rebuilt.uid = se.uid;
          act.exs[i] = rebuilt;
        } else {
          se.exId = 'smith-machine-romanian-deadlift';
        }
        activeChanged = true;
      }
    }
  }

  for (const [exId, cams] of Object.entries(PHASE1_EXERCISE_CAMS)) {
    const prev = args.rows.get(exId);
    const next: ExRow = { ...(prev ?? { id: exId }), cams: [...cams] };
    delete next.camPref;
    args.rows.set(exId, next);
    dirtyRowIds.add(exId);
  }

  for (const row of args.rows.values()) {
    if (dirtyRowIds.has(row.id)) continue;
    if (row.camPref !== undefined) {
      const migrated = normalizeCamList(row.camPref);
      const ex = args.resolveEx(row.id);
      const effCams = migrated.length ? migrated : (ex ? defaultCamsForExercise(ex) : [DEFAULT_FALLBACK_CAM]);
      const next: ExRow = { ...row, cams: effCams };
      delete next.camPref;
      args.rows.set(row.id, next);
      dirtyRowIds.add(row.id);
    }
  }

  for (const id of dirtyRowIds) {
    const row = args.rows.get(id);
    if (row) changedRows.push(row);
  }
  return { changedRoutines, changedRows, activeChanged };
}

export function applySmithBssMigration(args: {
  routines: Map<string, Routine>;
  rows: Map<string, ExRow>;
  sessions?: Map<string, LiftSession>;
  videos?: Map<string, VideoMeta>;
  activeSession?: LiftSession | null;
  resolveEx: (id: string) => Exercise | undefined;
  prevFor: (id: string) => SessionEx | null;
  bestE1For: (id: string) => number | null;
  unit: 'lb' | 'kg';
}): {
  changedRoutines: Routine[];
  changedRows: ExRow[];
  changedSessions: LiftSession[];
  changedVideos: VideoMeta[];
  activeChanged: boolean;
} {
  const OLD_ID = 'bulgarian-split-squat';
  const NEW_ID = 'smith-machine-bulgarian-split-squat';
  const changedRoutines: Routine[] = [];
  const changedRows: ExRow[] = [];
  const changedSessions: LiftSession[] = [];
  const changedVideos: VideoMeta[] = [];
  const migratedSessionIds = new Set<string>();
  let activeChanged = false;

  const prevRow = args.rows.get(NEW_ID);
  const desiredCams = [...(PHASE1_EXERCISE_CAMS[NEW_ID] ?? ['Smith Cam'])];
  if (!prevRow || JSON.stringify(prevRow.cams ?? []) !== JSON.stringify(desiredCams)) {
    const nextRow: ExRow = { ...(prevRow ?? { id: NEW_ID }), cams: desiredCams };
    delete nextRow.camPref;
    args.rows.set(NEW_ID, nextRow);
    changedRows.push(nextRow);
  }

  for (const rt of args.routines.values()) {
    let dirty = false;
    for (const it of rt.items) {
      if (it.exId === OLD_ID) {
        it.exId = NEW_ID;
        dirty = true;
      }
    }
    if (dirty) changedRoutines.push(rt);
  }

  if (args.sessions) {
    for (const sess of args.sessions.values()) {
      if (sess.status !== 'done') continue;
      if (sess.routineId !== 'day-lower-2' || sess.startMs < 1794000000000) continue;
      let sDirty = false;
      for (const se of sess.exs) {
        if (se.exId === OLD_ID) {
          se.exId = NEW_ID;
          sDirty = true;
        }
      }
      if (sDirty) {
        changedSessions.push(sess);
        migratedSessionIds.add(sess.id);
      }
    }
  }

  if (args.videos && migratedSessionIds.size > 0) {
    for (const vm of args.videos.values()) {
      if (vm.exId === OLD_ID && migratedSessionIds.has(vm.sessionId)) {
        vm.exId = NEW_ID;
        changedVideos.push(vm);
      }
    }
  }

  const act = args.activeSession;
  if (act && act.status === 'active') {
    for (let i = 0; i < act.exs.length; i++) {
      const se = act.exs[i];
      if (se.exId === OLD_ID && !se.sets.some((st) => st.done)) {
        const nextEx = args.resolveEx(NEW_ID);
        const workCount = Math.max(1, se.sets.filter((st) => st.kind !== 'w').length);
        if (nextEx) {
          const rebuilt = buildExercise(
            NEW_ID,
            workCount,
            args.prevFor(NEW_ID),
            !!se.ss,
            se.slot ?? i,
            { rx: se.rx, ex: nextEx, base1RmKg: args.bestE1For(NEW_ID), unit: args.unit },
          );
          rebuilt.uid = se.uid;
          act.exs[i] = rebuilt;
        } else {
          se.exId = NEW_ID;
        }
        activeChanged = true;
      }
    }
  }

  return { changedRoutines, changedRows, changedSessions, changedVideos, activeChanged };
}

/** One-time cleanup retiring `Smith Wide` from saved exercise rows, set configs, and video metadata. */
export function applyRetireSmithWideMigration(args: {
  rows: Map<string, ExRow>;
  sessions?: Map<string, LiftSession>;
  videos?: Map<string, VideoMeta>;
  activeSession?: LiftSession | null;
  resolveEx: (id: string) => Exercise | undefined;
}): {
  changedRows: ExRow[];
  changedSessions: LiftSession[];
  deletedVideoIds: string[];
  activeChanged: boolean;
} {
  const changedRows: ExRow[] = [];
  const changedSessions: LiftSession[] = [];
  const deletedVideoIds: string[] = [];
  const deletedIdSet = new Set<string>();
  let activeChanged = false;

  for (const row of args.rows.values()) {
    const rawCams = [...(row.cams ?? []), ...(row.camPref ? [row.camPref] : [])];
    const hadSmithWide = rawCams.some((c) => c.trim().toLowerCase() === 'smith wide');
    const cleaned = normalizeCamList(rawCams);
    if (!hadSmithWide && row.camPref === undefined && cleaned.length > 0) continue;

    let nextCams = cleaned;
    if (row.id === 'pull-up' && (hadSmithWide || nextCams.length === 0)) {
      nextCams = ['Smith Cam'];
    } else if (row.id === 'dumbbell-lateral-raise' && (hadSmithWide || nextCams.length === 0)) {
      nextCams = ['Rack Cam'];
    } else if (nextCams.length === 0) {
      const p1 = PHASE1_EXERCISE_CAMS[row.id];
      const ex = args.resolveEx(row.id);
      nextCams = p1 ? [...p1] : (ex ? defaultCamsForExercise(ex) : [DEFAULT_FALLBACK_CAM]);
    }
    const nextRow: ExRow = { ...row, cams: nextCams };
    delete nextRow.camPref;
    args.rows.set(row.id, nextRow);
    changedRows.push(nextRow);
  }

  if (args.videos) {
    for (const vm of [...args.videos.values()]) {
      if ((vm.camera ?? '').trim().toLowerCase() === 'smith wide') {
        args.videos.delete(vm.id);
        deletedVideoIds.push(vm.id);
        deletedIdSet.add(vm.id);
      }
    }
  }

  const scrubSession = (sess: LiftSession): boolean => {
    let dirty = false;
    for (const se of sess.exs) {
      if (se.cams?.some((c) => c.trim().toLowerCase() === 'smith wide') || se.camPref?.trim().toLowerCase() === 'smith wide') {
        const cleaned = normalizeCamList([...(se.cams ?? []), ...(se.camPref ? [se.camPref] : [])]);
        if (cleaned.length) {
          se.cams = cleaned;
        } else {
          const ex = args.resolveEx(se.exId);
          se.cams = ex ? defaultCamsForExercise(ex) : [DEFAULT_FALLBACK_CAM];
        }
        delete se.camPref;
        dirty = true;
      }
      for (const st of se.sets) {
        if (st.vids && st.vids.some((id) => deletedIdSet.has(id))) {
          st.vids = st.vids.filter((id) => !deletedIdSet.has(id));
          if (st.vids.length === 0) delete st.vids;
          dirty = true;
        }
      }
    }
    return dirty;
  };

  if (args.sessions) {
    for (const sess of args.sessions.values()) {
      if (scrubSession(sess)) changedSessions.push(sess);
    }
  }
  if (args.activeSession && scrubSession(args.activeSession)) {
    activeChanged = true;
  }

  return { changedRows, changedSessions, deletedVideoIds, activeChanged };
}

function pickDef(r: ExRow): Partial<Exercise> {
  const o: Partial<Exercise> = {};
  if (r.name) o.name = r.name;
  if (r.type) o.type = r.type;
  if (r.equip) o.equip = r.equip;
  if (r.primary) o.primary = r.primary;
  if (r.secondary) o.secondary = r.secondary;
  return o;
}

export const lifts = new LiftStore();
