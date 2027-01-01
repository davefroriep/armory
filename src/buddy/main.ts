// RackClip Buddy Phone-Cam Web Beta — full-screen 100dvh native-camera shell.
// Isolation invariant: imports ONLY ./* and ../rackclip (tests/buddy.test.ts enforces it).

import './styles.css';
import {
  RackClipClient,
  isRackClipError,
  rackClipRetryAfterMs,
  type BuddyJobResult,
  type BuddyJobStatus,
  type BuddySessionClipSummary,
  type BuddySessionListing,
  type RackClipSidecar,
  type RackEquipment,
} from '../rackclip';
import { finalizeUploadedPrefix, CaptureController, type ClipUpload, type SessionCreds } from './capture';
import { BUDDY_PUBLIC_APP_URL, MAX_RECORDING_SEC, normalizeOrigin, resolveApiOrigin } from './config';
import { append, armConfirm, clear, h, openSheet, type SheetHandle } from './dom';
import { JobWatcher, isGoneError } from './jobs';
import { openPlayer } from './player';
import { classifyCameraError, openCameraStream, pickRecorderMime, stopStream, WakeLockKeeper } from './recorder';
import { BuddyStorage, resolveBrowserKV, type BuddyPrefs, type ClipTags, type StoredSession } from './storage';
import {
  describeBuddyError,
  describeClipStatus,
  describeExpiry,
  formatBytes,
  formatClock,
  isJobTerminal,
  summarizeAnalytics,
  summarizeReadyPill,
} from './status';

// ---------------------------------------------------------------------------
// Optional tags (zero-input by default — leave on Auto for automatic naming)
// ---------------------------------------------------------------------------

interface LiftTag { key: string; label: string; exName?: string; exType?: 'weight' | 'bodyweight' | 'time' }
const LIFT_TAGS: LiftTag[] = [
  { key: '', label: 'Auto' },
  { key: 'squat', label: 'Squat', exName: 'Squat', exType: 'weight' },
  { key: 'bench', label: 'Bench', exName: 'Bench Press', exType: 'weight' },
  { key: 'deadlift', label: 'Deadlift', exName: 'Deadlift', exType: 'weight' },
  { key: 'press', label: 'Press', exName: 'Overhead Press', exType: 'weight' },
  { key: 'row', label: 'Row', exName: 'Row', exType: 'weight' },
  { key: 'pullup', label: 'Pull-up', exName: 'Pull-Up', exType: 'bodyweight' },
  { key: 'hold', label: 'Timed hold', exName: 'Timed Hold', exType: 'time' },
];
const EQUIP_TAGS: Array<{ key: '' | RackEquipment; label: string }> = [
  { key: '', label: 'Auto' },
  { key: 'bb', label: 'Barbell' },
  { key: 'smith', label: 'Smith' },
  { key: 'cable', label: 'Cable' },
  { key: 'machine', label: 'Machine' },
  { key: 'db', label: 'Dumbbell' },
  { key: 'bw', label: 'Bodyweight' },
];

// ---------------------------------------------------------------------------
// Clip view model
// ---------------------------------------------------------------------------

interface ClipView {
  clipId: string;
  createdAtMs: number;
  serverStatus: string | null;
  clipMeta: RackClipSidecar | null;
  job: BuddyJobStatus | null;
  result: BuddyJobResult | null;
  upload: ClipUpload | null;
  watcher: JobWatcher | null;
  pollIssue: string | null;
  durationSec: number | null;
  tags: ClipTags;
  autoName: string | null;
  videoUrl: string | null;
  note: string | null;
  busy: 'deleting' | 'recovering' | null;
  actionError: string | null;
}

type Tone = 'info' | 'warn' | 'error';

const clipDisplayName = (v: ClipView): string =>
  (v.result?.clip.lift.exName || v.autoName || v.tags.exName || '').trim();

const isClipProcessing = (v: ClipView): boolean => {
  if (v.upload && ['recording', 'uploading', 'finalizing'].includes(v.upload.phase)) return true;
  if (v.job && (v.job.state === 'queued' || v.job.state === 'running')) return true;
  return v.serverStatus === 'finalizing';
};

class BuddyApp {
  private readonly storage = new BuddyStorage(resolveBrowserKV());
  private prefs: BuddyPrefs = this.storage.loadPrefs();
  private readonly isDev = Boolean(import.meta.env?.DEV);
  private readonly apiOrigin = resolveApiOrigin(window.location, this.prefs.apiOriginOverride, this.isDev);
  private readonly client = new RackClipClient({ baseUrl: () => this.apiOrigin });
  private session: StoredSession | null = null;
  private sessionPromise: Promise<StoredSession> | null = null;
  private readonly views = new Map<string, ClipView>();
  private stream: MediaStream | null = null;
  private audioOn = false;
  private cameraWanted = false;
  private cameraStarting = false;
  private cameraError: string | null = null;
  private cameraInsecure = false;
  private hasMultiCam = false;
  private recentClipId: string | null = null;
  private clipsSheet: SheetHandle | null = null;
  private readonly wake = new WakeLockKeeper(navigator as never, document);
  private renderQueued = new Set<string>();
  private renderRaf = 0;
  private recTimer = 0;
  private maxClipBytes = 0;
  private maxChunksPerClip = 0;
  private readonly capture: CaptureController;

  // Full-screen HUD + viewfinder refs
  private readonly root: HTMLElement;
  private readonly preview = h('video', {
    class: 'rb-preview',
    playsinline: true,
    'webkit-playsinline': true,
    muted: true,
    autoplay: true,
    'aria-label': 'Camera preview',
  });
  private readonly camOverlay = h('div', { class: 'rb-cam-overlay' });
  private readonly brandPill = h('button', {
    class: 'rb-fpill rb-brand-pill',
    type: 'button',
    'data-testid': 'session-chip',
    'aria-label': 'RackClip session & settings',
  }, h('b', null, 'RackClip'), h('em', null, 'beta'));
  private readonly recBadge = h('div', { class: 'rb-fpill rb-rec-pill', hidden: true, 'data-testid': 'rec-badge' }, h('i'), h('span', null, '0:00'));
  private readonly liveUpload = h('div', { class: 'rb-fpill rb-live-upload', hidden: true, 'data-testid': 'live-upload' });
  private readonly clipsDot = h('i', { class: 'rb-proc-dot', hidden: true });
  private readonly clipsText = h('span', null, 'Clips (0)');
  private readonly clipsBtn = h('button', {
    class: 'rb-fpill rb-clips-btn',
    type: 'button',
    'data-testid': 'clips-btn',
    'aria-label': 'Open clips library',
  }, this.clipsDot, this.clipsText);
  private readonly settingsBtn = h('button', {
    class: 'rb-fpill rb-fpill-icon',
    type: 'button',
    'aria-label': 'Settings',
    'data-testid': 'settings',
  }, '⚙');
  private readonly banners = h('div', { class: 'rb-banners', 'aria-live': 'polite' });
  private readonly camNote = h('div', { class: 'rb-cam-note', hidden: true });
  private readonly recentPill = h('div', { class: 'rb-recent-pill', hidden: true, 'data-testid': 'recent-pill', role: 'status', 'aria-live': 'polite' });
  private readonly tagBtn = h('button', {
    class: 'rb-fpill rb-tag-btn',
    type: 'button',
    'data-testid': 'tag-btn',
    'aria-label': 'Optional lift tag',
  }, 'Tag: Auto ▾');
  private readonly recordBtn = h('button', {
    class: 'rb-record',
    type: 'button',
    'aria-label': 'Record',
    'data-testid': 'record',
  }, h('span', { class: 'rb-record-dot' }));
  private readonly recordLabel = h('span', { class: 'rb-record-label' }, 'Record');
  private readonly flipBtn = h('button', {
    class: 'rb-fpill rb-fpill-icon rb-flip-btn',
    type: 'button',
    'aria-label': 'Switch camera',
    'data-testid': 'flip-btn',
  }, '⟲');

  // Clips sheet live list refs (kept in sync even while sheet is open)
  private readonly list = h('ol', { class: 'rb-clips', 'data-testid': 'clip-list' });
  private readonly emptyNote = h('p', { class: 'rb-empty' }, 'No clips yet. Prop the phone so your whole lift is in frame, tap record, and tap again when the set finishes.');
  private readonly clipsSheetTitle = h('h2', null, 'Clips (0)');
  private readonly toastEl = h('div', { class: 'rb-toast', role: 'status', 'aria-live': 'polite', hidden: true });
  private toastTimer = 0;

  constructor(root: HTMLElement) {
    this.root = root;
    this.capture = new CaptureController({
      client: this.client,
      getSession: () => this.ensureSession().then((s): SessionCreds => ({ sessionId: s.sessionId, token: s.token })),
      storage: this.storage,
      maxRecordingSec: MAX_RECORDING_SEC,
      onState: (st) => {
        this.renderRecordControls();
        this.renderRecentPill();
        if (st === 'idle' && document.visibilityState === 'hidden') this.releaseCamera(false);
      },
      onClip: (clip) => this.addLocalClip(clip),
      onClipChange: (clip) => this.onClipChange(clip),
      onNotice: (m, tone) => this.toast(m, tone),
      getLimits: () => ({
        ...(this.maxClipBytes ? { maxClipBytes: this.maxClipBytes } : {}),
        ...(this.maxChunksPerClip ? { maxChunksPerClip: this.maxChunksPerClip } : {}),
      }),
    });
  }

  // -------------------------------------------------------------------------
  // Boot
  // -------------------------------------------------------------------------

  boot(): void {
    this.renderShell();
    if (!this.storage.persistent) {
      this.banner('storage', 'warn', 'Private browsing: your clip list will be lost if you reload.');
    }
    if (!window.isSecureContext) {
      this.cameraInsecure = true;
      this.cameraError = 'The camera only works on the secure page.';
    } else if (typeof MediaRecorder === 'undefined') {
      this.cameraError = 'This browser cannot record video. Update iOS (14.3+) or use Chrome.';
    }
    this.renderCamera();
    this.renderClipsButton();
    this.installLifecycle();
    void this.loadSessionAndLibrary();
    void this.maybeAutoStartCamera();
  }

  private installLifecycle(): void {
    document.addEventListener('visibilitychange', () => {
      const hidden = document.visibilityState === 'hidden';
      if (hidden) {
        void this.capture.handleVisibility(true).then((was) => {
          if (was === 'recording') this.toast('Recording stopped because the app went to the background — clip saved.', 'info');
          if (document.visibilityState === 'hidden') this.releaseCamera(false);
        });
      } else {
        for (const v of this.views.values()) v.watcher?.poke();
        if (this.cameraWanted && !this.stream) void this.startCamera();
      }
    });
    window.addEventListener('pagehide', () => this.capture.handlePageHide());
    window.addEventListener('online', () => {
      this.clearBanner('offline');
      for (const v of this.views.values()) {
        v.upload?.queue.resume();
        v.watcher?.poke();
      }
      if (!this.session) void this.loadSessionAndLibrary();
    });
    window.addEventListener('offline', () => {
      this.banner('offline', 'warn', "You're offline — active clips keep saving and upload when back online.");
    });
    window.addEventListener('beforeunload', (ev) => {
      if (this.capture.state === 'recording' || [...this.views.values()].some((v) => v.upload && v.upload.queueSnap.pendingCount > 0)) {
        ev.preventDefault();
      }
    });
  }

  // -------------------------------------------------------------------------
  // Session
  // -------------------------------------------------------------------------

  private ensureSession(): Promise<StoredSession> {
    if (this.session && this.session.expiresAtMs > Date.now() + 60_000) return Promise.resolve(this.session);
    if (!this.sessionPromise) {
      this.sessionPromise = this.mintSession().finally(() => { this.sessionPromise = null; });
    }
    return this.sessionPromise;
  }

  private async mintSession(): Promise<StoredSession> {
    try {
      const label = this.prefs.displayName.trim();
      const created = await this.client.createBuddySession(label ? { label } : {});
      const s: StoredSession = {
        sessionId: created.sessionId,
        token: created.token,
        createdAtMs: created.createdAtMs,
        expiresAtMs: created.expiresAtMs,
        label,
        apiOrigin: this.apiOrigin,
      };
      this.storage.saveSession(s);
      this.session = s;
      this.maxClipBytes = created.limits.maxClipBytes;
      this.maxChunksPerClip = created.limits.maxChunksPerClip;
      this.clearBanner('session');
      return s;
    } catch (err) {
      const retry = rackClipRetryAfterMs(err);
      const msg = isRackClipError(err) && err.status === 429
        ? `Too many new sessions from this network right now${retry ? ` — try again in ${Math.ceil(retry / 60_000)} min` : ''}.`
        : `Couldn't start a session: ${describeBuddyError(err)}`;
      this.banner('session', 'error', msg, { label: 'Retry', run: () => void this.loadSessionAndLibrary() });
      throw err;
    }
  }

  private async loadSessionAndLibrary(): Promise<void> {
    const { session, reason } = this.storage.loadSession(this.apiOrigin);
    if (reason === 'expired') this.toast('Your previous session expired — starting a fresh one.', 'info');
    if (session) {
      this.session = session;
      await this.refreshLibrary();
    } else {
      try {
        await this.ensureSession();
      } catch {
        /* banner already shown */
      }
    }
    this.renderList();
  }

  private async refreshLibrary(): Promise<void> {
    const s = this.session;
    if (!s) return;
    let listing: BuddySessionListing;
    try {
      listing = await this.client.listBuddySession(s.sessionId, s.token);
    } catch (err) {
      if (isGoneError(err)) {
        this.resetSessionLocal();
        this.toast(`${describeBuddyError(err)} Started a fresh session.`, 'warn');
        await this.ensureSession().catch(() => undefined);
        this.renderList();
        return;
      }
      this.banner('session', 'error', `Couldn't load your clips: ${describeBuddyError(err)}`, {
        label: 'Retry',
        run: () => void this.refreshLibrary().then(() => this.renderList()),
      });
      return;
    }
    this.clearBanner('session');
    if (listing.limits) {
      this.maxClipBytes = listing.limits.maxClipBytes;
      this.maxChunksPerClip = listing.limits.maxChunksPerClip;
    }
    if (listing.expiresAtMs && listing.expiresAtMs !== s.expiresAtMs) {
      this.session = { ...s, expiresAtMs: listing.expiresAtMs };
      this.storage.saveSession(this.session);
    }
    const serverIds = new Set(listing.clips.map((c) => c.clipId));
    for (const [id, v] of this.views) {
      if (!serverIds.has(id) && !v.upload) this.dropView(id);
    }
    for (const c of listing.clips) this.mergeServerClip(c);
    this.recoverPending(listing);
    this.renderList();
  }

  private resetSessionLocal(): void {
    for (const v of this.views.values()) {
      v.watcher?.stop();
      v.upload?.queue.abort();
    }
    this.views.clear();
    this.recentClipId = null;
    this.storage.clearSession();
    this.session = null;
    this.renderList();
  }

  private activeUploads(): number {
    return [...this.views.values()].filter((v) => v.upload && ['recording', 'uploading', 'finalizing'].includes(v.upload.phase)).length;
  }

  private async newSession(): Promise<void> {
    if (this.capture.state !== 'idle') {
      this.toast('Stop recording before starting a new session.', 'warn');
      return;
    }
    const busy = this.activeUploads();
    if (busy) {
      this.toast(`Wait for ${busy} clip${busy === 1 ? '' : 's'} to finish uploading before starting a new session.`, 'warn');
      return;
    }
    this.resetSessionLocal();
    try {
      await this.ensureSession();
      this.toast('New session started.', 'info');
    } catch {
      /* banner shown */
    }
    this.renderList();
  }

  // -------------------------------------------------------------------------
  // Clip views
  // -------------------------------------------------------------------------

  private newView(clipId: string, createdAtMs: number): ClipView {
    return {
      clipId, createdAtMs, serverStatus: null, clipMeta: null, job: null, result: null, upload: null, watcher: null,
      pollIssue: null, durationSec: null, tags: {}, autoName: null, videoUrl: null, note: null, busy: null, actionError: null,
    };
  }

  private mergeServerClip(c: BuddySessionClipSummary): void {
    let v = this.views.get(c.clipId);
    if (!v) {
      v = this.newView(c.clipId, c.createdAtMs);
      this.views.set(c.clipId, v);
    }
    v.serverStatus = c.status;
    if (c.job) v.job = { ...c.job, ...(v.job?.result ? { result: v.job.result } : {}) };
    if (c.clip) {
      v.clipMeta = c.clip;
      v.durationSec = c.clip.media.durationSec || v.durationSec;
      if (c.clip.lift.exName) v.autoName = c.clip.lift.exName;
    }
    if (c.urls.video) v.videoUrl = c.urls.video;
    if ((c.job && !isJobTerminal(c.job)) || (!c.job && c.status === 'finalizing')) {
      this.watch(v);
      if (!this.recentClipId) this.recentClipId = v.clipId;
    }
    this.queueRender(v.clipId);
  }

  private addLocalClip(clip: ClipUpload): void {
    const v = this.newView(clip.clipId, clip.startedAtMs);
    v.upload = clip;
    v.tags = { ...clip.tags };
    this.views.set(clip.clipId, v);
    this.recentClipId = clip.clipId;
    this.renderList();
  }

  private onClipChange(clip: ClipUpload): void {
    const v = this.views.get(clip.clipId);
    if (!v) return;
    v.tags = { ...clip.tags };
    if (clip.durationSec) v.durationSec = clip.durationSec;
    if (clip.note) v.note = clip.note;
    if (clip.phase === 'uploading' || clip.phase === 'finalizing') {
      this.recentClipId = clip.clipId;
    }
    if (clip.phase === 'finalized' && clip.result) {
      v.job = clip.result.job;
      v.videoUrl = clip.result.videoUrl;
      v.serverStatus = clip.result.job.state;
      v.upload = null;
      this.recentClipId = clip.clipId;
      if (isJobTerminal(v.job)) this.applyTerminalJob(v, v.job);
      else this.watch(v);
    } else if (clip.phase === 'discarded') {
      if (this.recentClipId === clip.clipId) this.recentClipId = null;
      this.dropView(clip.clipId);
      this.renderList();
      return;
    }
    this.queueRender(v.clipId);
  }

  private dropView(clipId: string): void {
    const v = this.views.get(clipId);
    if (!v) return;
    v.watcher?.stop();
    this.views.delete(clipId);
    if (this.recentClipId === clipId) this.recentClipId = null;
    this.list.querySelector(`[data-clip="${CSS.escape(clipId)}"]`)?.remove();
  }

  private watch(v: ClipView): void {
    const s = this.session;
    if (!s || v.watcher?.active) return;
    v.watcher?.stop();
    const w = new JobWatcher({
      fetchJob: (signal) => this.client.getBuddyJob(s.sessionId, s.token, v.clipId, { signal }),
      onUpdate: (job) => {
        v.job = job;
        v.serverStatus = job.state;
        v.pollIssue = null;
        if (isJobTerminal(job)) this.applyTerminalJob(v, job);
        this.queueRender(v.clipId);
      },
      onIssue: (m) => {
        v.pollIssue = m;
        this.queueRender(v.clipId);
      },
      onGone: (err) => {
        if (isRackClipError(err) && err.status === 404) {
          this.dropView(v.clipId);
          this.renderList();
        } else {
          v.pollIssue = describeBuddyError(err);
          this.queueRender(v.clipId);
        }
      },
      onStuck: () => {
        v.pollIssue = 'Still waiting on the server — re-checking this clip.';
        this.queueRender(v.clipId);
        void this.refreshLibrary();
      },
      isPaused: () => document.visibilityState === 'hidden',
    });
    v.watcher = w;
    w.start();
  }

  private applyTerminalJob(v: ClipView, job: BuddyJobStatus): void {
    if (job.result) {
      v.result = job.result;
      v.clipMeta = job.result.clip;
      v.durationSec = job.result.clip.media.durationSec || v.durationSec;
      if (job.result.clip.lift.exName) v.autoName = job.result.clip.lift.exName;
      if (job.result.urls.video) v.videoUrl = job.result.urls.video;
    }
  }

  private recoverPending(listing: BuddySessionListing): void {
    const pend = this.storage.listPending(listing.sessionId);
    for (const p of pend) {
      const c = listing.clips.find((x) => x.clipId === p.clipId);
      const v = this.views.get(p.clipId);
      if (!c || !v) {
        this.storage.removePending(p.clipId);
        continue;
      }
      if (v.upload) continue;
      if (c.status === 'uploading') {
        v.tags = p.tags ?? v.tags;
        void this.recoverClip(v, c.chunkCount, p.mime, p.autoTrim ?? this.prefs.autoTrim, true);
      } else {
        this.storage.removePending(p.clipId);
      }
    }
  }

  private async recoverClip(v: ClipView, serverChunks: number, mime: string, autoTrim: boolean, auto: boolean): Promise<void> {
    const s = this.session;
    if (!s || v.busy) return;
    v.busy = 'recovering';
    v.actionError = null;
    this.recentClipId = v.clipId;
    this.queueRender(v.clipId);
    try {
      if (serverChunks < 1) {
        await this.client.deleteBuddyClip(s.sessionId, s.token, v.clipId).catch((e) => {
          if (!(isRackClipError(e) && e.status === 404)) throw e;
        });
        this.storage.removePending(v.clipId);
        this.dropView(v.clipId);
        this.renderList();
        if (auto) this.toast('An interrupted clip had nothing uploaded — removed it.', 'info');
        return;
      }
      const out = await finalizeUploadedPrefix(this.client, { sessionId: s.sessionId, token: s.token }, v.clipId, serverChunks, {
        ...(mime ? { mime: mime.split(';', 1)[0] } : {}),
        autoTrim,
        ...v.tags,
      });
      this.storage.removePending(v.clipId);
      if (!out) {
        v.actionError = 'Nothing usable reached the server for this clip.';
      } else {
        v.note = `Recovered after an interruption (${out.totalChunks} part${out.totalChunks === 1 ? '' : 's'} saved).`;
        v.job = out.result.job;
        v.videoUrl = out.result.videoUrl;
        v.serverStatus = out.result.job.state;
        if (isJobTerminal(v.job)) this.applyTerminalJob(v, v.job);
        else this.watch(v);
        if (auto) this.toast('Recovered a clip that was interrupted — processing it now.', 'info');
      }
    } catch (err) {
      v.actionError = `Recovery failed: ${describeBuddyError(err)}`;
    } finally {
      v.busy = null;
      this.queueRender(v.clipId);
    }
  }

  private async recoverFromServer(v: ClipView): Promise<void> {
    const s = this.session;
    if (!s) return;
    try {
      const listing = await this.client.listBuddySession(s.sessionId, s.token);
      const c = listing.clips.find((x) => x.clipId === v.clipId);
      if (!c) {
        this.dropView(v.clipId);
        this.renderList();
        return;
      }
      if (c.status !== 'uploading') {
        this.mergeServerClip(c);
        return;
      }
      await this.recoverClip(v, c.chunkCount, c.mime, this.prefs.autoTrim, false);
    } catch (err) {
      v.actionError = `Couldn't check this clip: ${describeBuddyError(err)}`;
      this.queueRender(v.clipId);
    }
  }

  private async deleteClip(v: ClipView): Promise<void> {
    const s = this.session;
    if (!s) return;
    v.busy = 'deleting';
    v.actionError = null;
    this.queueRender(v.clipId);
    try {
      await this.client.deleteBuddyClip(s.sessionId, s.token, v.clipId);
    } catch (err) {
      if (!(isRackClipError(err) && err.status === 404)) {
        v.busy = null;
        v.actionError = `Delete failed: ${describeBuddyError(err)}`;
        this.queueRender(v.clipId);
        throw err;
      }
    }
    v.watcher?.stop();
    v.upload?.markDeleted();
    this.storage.removePending(v.clipId);
    this.dropView(v.clipId);
    this.renderList();
  }

  private async openClip(v: ClipView): Promise<void> {
    const s = this.session;
    if (!s) return;
    const idx = this.clipNumber(v);
    const name = clipDisplayName(v);
    openPlayer({
      title: name || `Clip #${idx}`,
      pathOn: this.prefs.pathOn,
      speed: this.prefs.speed,
      onPrefs: (patch) => { this.prefs = this.storage.savePrefs(patch); },
      onDelete: () => this.deleteClip(v),
      load: async () => {
        let result = v.result;
        if (!result) {
          const job = await this.client.getBuddyJob(s.sessionId, s.token, v.clipId);
          v.job = job;
          if (job.result) this.applyTerminalJob(v, job);
          result = v.result;
        }
        const videoPath = result?.urls.video || v.videoUrl || `sessions/${s.sessionId}/${v.clipId}/clip.mp4`;
        return {
          videoUrl: this.client.buddyFileUrl(videoPath, s.token),
          analytics: result?.analytics ?? null,
          load: result?.load ?? null,
          ...(result?.clip.lift.exName ? { exName: result.clip.lift.exName } : {}),
        };
      },
    });
  }

  private clipNumber(v: ClipView): number {
    const ordered = [...this.views.values()].sort((a, b) => a.createdAtMs - b.createdAtMs);
    return ordered.indexOf(v) + 1;
  }

  // -------------------------------------------------------------------------
  // Camera + recording
  // -------------------------------------------------------------------------

  private async maybeAutoStartCamera(): Promise<void> {
    if (!window.isSecureContext || this.cameraError) return;
    try {
      const st = await navigator.permissions?.query({ name: 'camera' as PermissionName });
      if (st?.state === 'granted') await this.startCamera();
    } catch (err) {
      console.info('[buddy] camera permission query unsupported', err);
    }
  }

  private async startCamera(): Promise<void> {
    if (this.cameraStarting || this.stream) return;
    this.cameraStarting = true;
    this.cameraError = null;
    this.renderCamera();
    try {
      const cam = await openCameraStream(navigator.mediaDevices, window.isSecureContext, this.prefs.facing);
      this.stream = cam.stream;
      this.audioOn = cam.audio;
      this.cameraWanted = true;
      this.preview.srcObject = cam.stream;
      this.preview.muted = true;
      await this.preview.play().catch((e) => console.warn('[buddy] preview play() rejected', e));
      this.camNote.hidden = !cam.audioNote;
      this.camNote.textContent = cam.audioNote ?? '';
      const vt = cam.stream.getVideoTracks()[0];
      vt?.addEventListener('ended', () => {
        if (this.stream !== cam.stream) return;
        void (async () => {
          await this.capture.stop('error');
          this.releaseCamera(false, true);
          this.cameraError = 'The camera was turned off (another app may have taken it). Tap Start camera.';
          this.renderCamera();
        })();
      });
      void this.wake.enable();
      void this.refreshFlipAvailability();
    } catch (err) {
      const ce = classifyCameraError(err);
      this.cameraInsecure = ce.kind === 'insecure';
      this.cameraError = ce.message;
    } finally {
      this.cameraStarting = false;
      this.renderCamera();
    }
  }

  private releaseCamera(forget: boolean, force = false): void {
    if (!force && this.capture.state !== 'idle') return;
    stopStream(this.stream);
    this.stream = null;
    this.preview.srcObject = null;
    if (forget) this.cameraWanted = false;
    void this.wake.disable();
    this.renderCamera();
  }

  private async refreshFlipAvailability(): Promise<void> {
    try {
      const devs = await navigator.mediaDevices.enumerateDevices();
      this.hasMultiCam = devs.filter((d) => d.kind === 'videoinput').length >= 2;
    } catch (err) {
      console.warn('[buddy] enumerateDevices failed', err);
      this.hasMultiCam = false;
    }
    this.renderFlipButton();
  }

  private renderFlipButton(): void {
    this.flipBtn.classList.toggle('is-invisible', !this.stream || !this.hasMultiCam);
    this.flipBtn.disabled = !this.stream || !this.hasMultiCam || this.capture.state !== 'idle';
  }

  private async flipCamera(): Promise<void> {
    if (this.capture.state !== 'idle') return;
    this.prefs = this.storage.savePrefs({ facing: this.prefs.facing === 'environment' ? 'user' : 'environment' });
    this.releaseCamera(false);
    await this.startCamera();
  }

  private currentTags(): ClipTags {
    const lift = LIFT_TAGS.find((t) => t.key === this.prefs.liftTag);
    const eq = EQUIP_TAGS.find((t) => t.key === this.prefs.equipmentTag);
    const tags: ClipTags = {};
    if (lift?.exName) tags.exName = lift.exName;
    if (lift?.exType) tags.exType = lift.exType;
    if (eq?.key) tags.equipment = eq.key;
    return tags;
  }

  private async onRecordTap(): Promise<void> {
    if (!this.stream) {
      await this.startCamera();
      return;
    }
    const mime = pickRecorderMime(
      typeof MediaRecorder !== 'undefined' && typeof MediaRecorder.isTypeSupported === 'function'
        ? (m) => MediaRecorder.isTypeSupported(m)
        : undefined,
      this.prefs.format,
    );
    try {
      await this.capture.toggle(this.stream, {
        mime,
        tags: this.currentTags(),
        autoTrim: this.prefs.autoTrim,
        getTags: () => this.currentTags(),
        getAutoTrim: () => this.prefs.autoTrim,
      });
    } catch (err) {
      this.toast(`Couldn't start recording: ${describeBuddyError(err)}`, 'error');
    }
  }

  // -------------------------------------------------------------------------
  // Full-screen 100dvh Shell Rendering
  // -------------------------------------------------------------------------

  private renderShell(): void {
    clear(this.root);
    this.brandPill.addEventListener('click', () => this.openSettings());
    this.settingsBtn.addEventListener('click', () => this.openSettings());
    this.clipsBtn.addEventListener('click', () => this.openClipsSheet());
    this.tagBtn.addEventListener('click', () => this.openTagSheet());
    this.recordBtn.addEventListener('click', () => void this.onRecordTap());
    this.flipBtn.addEventListener('click', () => void this.flipCamera());
    this.list.addEventListener('click', (ev) => this.onListClick(ev));

    this.renderTagButton();
    this.renderFlipButton();

    const hudTop = h('header', { class: 'rb-hud-top' },
      h('div', { class: 'rb-hud-top-left' }, this.brandPill, this.recBadge, this.liveUpload),
      h('div', { class: 'rb-hud-top-right' }, this.clipsBtn, this.settingsBtn),
    );

    const hudMid = h('div', { class: 'rb-hud-banners' }, this.banners, this.camNote);

    const hudBottom = h('div', { class: 'rb-hud-bottom' },
      this.recentPill,
      h('div', { class: 'rb-deck' },
        h('div', { class: 'rb-deck-left' }, this.tagBtn),
        h('div', { class: 'rb-deck-center' }, this.recordBtn, this.recordLabel),
        h('div', { class: 'rb-deck-right' }, this.flipBtn),
      ),
    );

    append(this.root,
      h('section', { class: 'rb-stage', 'aria-label': 'Camera viewfinder' },
        this.preview,
        h('div', { class: 'rb-scrim-top', 'aria-hidden': 'true' }),
        h('div', { class: 'rb-scrim-bottom', 'aria-hidden': 'true' }),
        this.camOverlay,
        hudTop,
        hudMid,
        hudBottom,
      ),
      this.toastEl,
    );
  }

  private renderTagButton(): void {
    const t = this.currentTags();
    const liftLabel = LIFT_TAGS.find((x) => x.key === this.prefs.liftTag)?.label ?? 'Auto';
    const eqLabel = EQUIP_TAGS.find((x) => x.key === this.prefs.equipmentTag)?.label;
    const summary = t.exName
      ? (eqLabel && this.prefs.equipmentTag ? `${liftLabel} · ${eqLabel}` : liftLabel)
      : (eqLabel && this.prefs.equipmentTag ? eqLabel : 'Auto');
    this.tagBtn.textContent = `Tag: ${summary} ▾`;
    this.tagBtn.classList.toggle('is-active', summary !== 'Auto');
  }

  private renderCamera(): void {
    clear(this.camOverlay);
    const live = !!this.stream;
    this.camOverlay.hidden = live && !this.cameraStarting;
    if (!live) {
      if (this.cameraStarting) {
        append(this.camOverlay, h('div', { class: 'rb-cam-card' }, h('p', null, 'Starting camera…')));
      } else if (this.cameraError) {
        const box = h('div', { class: 'rb-cam-card is-err', 'data-testid': 'camera-error' }, h('p', null, this.cameraError));
        if (this.cameraInsecure) {
          append(box, h('a', { class: 'rb-btn rb-btn-primary', href: BUDDY_PUBLIC_APP_URL }, 'Open the secure page'));
        } else if (typeof MediaRecorder !== 'undefined') {
          const retry = h('button', { class: 'rb-btn rb-btn-primary', type: 'button' }, 'Start camera');
          retry.addEventListener('click', () => void this.startCamera());
          append(box, retry);
        }
        append(this.camOverlay, box);
      } else {
        const start = h('button', { class: 'rb-btn rb-btn-primary', type: 'button', 'data-testid': 'start-camera' }, 'Start camera');
        start.addEventListener('click', () => void this.startCamera());
        append(this.camOverlay, h('div', { class: 'rb-cam-card' },
          h('strong', null, 'RackClip Buddy Cam'),
          h('p', null, 'Prop the phone so the whole lift is in frame. Lift name, reps, and bar path return automatically.'),
          start,
        ));
      }
    }
    this.renderFlipButton();
    this.renderRecordControls();
  }

  private renderRecordControls(): void {
    const st = this.capture.state;
    const live = !!this.stream;
    const rec = st === 'recording';
    this.recordBtn.classList.toggle('is-recording', rec);
    this.recordBtn.disabled = st === 'starting' || st === 'stopping' || (!live && !!this.cameraError && !this.cameraInsecure && typeof MediaRecorder === 'undefined');
    this.recordBtn.setAttribute('aria-label', rec ? 'Stop recording' : live ? 'Record' : 'Start camera');
    this.recordBtn.dataset.state = st;
    this.recordLabel.textContent = st === 'starting' ? 'Starting…'
      : rec ? 'Tap to stop'
        : st === 'stopping' ? 'Saving…'
          : live ? 'Record' : 'Camera';
    this.brandPill.hidden = rec;
    this.recBadge.hidden = !rec;
    this.renderFlipButton();
    if (rec && !this.recTimer) {
      this.recTimer = window.setInterval(() => this.renderRecTick(), 250);
    } else if (!rec && this.recTimer) {
      clearInterval(this.recTimer);
      this.recTimer = 0;
    }
    this.renderRecTick();
  }

  private renderRecTick(): void {
    const cur = this.capture.current;
    const span = this.recBadge.querySelector('span');
    if (span) span.textContent = formatClock(this.capture.elapsedSec);
    if (cur && this.capture.state === 'recording') {
      const q = cur.queueSnap;
      this.liveUpload.hidden = false;
      const waiting = q.state === 'backoff' || q.state === 'stalled';
      this.liveUpload.classList.toggle('is-wait', waiting);
      this.liveUpload.textContent = waiting
        ? `Offline · ${q.pendingCount} waiting`
        : `${q.acked}/${q.pushed} · ${formatBytes(q.uploadedBytes)}`;
    } else {
      this.liveUpload.hidden = true;
    }
  }

  private renderClipsButton(): void {
    const total = this.views.size;
    let active = 0;
    for (const v of this.views.values()) {
      if (isClipProcessing(v)) active += 1;
    }
    this.clipsDot.hidden = active === 0;
    this.clipsText.textContent = active > 0 ? `Clips (${total}) · ${active}` : `Clips (${total})`;
    this.clipsSheetTitle.textContent = `Clips (${total})`;
  }

  private renderRecentPill(): void {
    // Tuck cleanly while recording/starting so the next set has a 100% unobstructed viewfinder.
    if (this.capture.state === 'recording' || this.capture.state === 'starting') {
      this.recentPill.hidden = true;
      return;
    }
    const v = this.recentClipId ? this.views.get(this.recentClipId) ?? null : null;
    if (!v || v.upload?.phase === 'recording' || v.upload?.phase === 'discarded') {
      this.recentPill.hidden = true;
      return;
    }

    const local = v.upload
      ? { phase: v.upload.phase, queue: v.upload.queueSnap, error: v.upload.error, note: v.upload.note }
      : null;
    const badge = describeClipStatus({ local, job: v.job, serverStatus: v.serverStatus, pollIssue: v.pollIssue });
    const ready = v.job?.state === 'done';
    const name = clipDisplayName(v);

    this.recentPill.hidden = false;
    this.recentPill.dataset.tone = badge.tone;
    clear(this.recentPill);

    const dot = h('i', { class: `rb-recent-dot tone-${badge.tone}` });
    let text = badge.label;
    if (ready) {
      text = summarizeReadyPill(name, v.result?.analytics);
    } else if (local && local.phase === 'uploading' && local.queue.pushed > 0) {
      text = `${badge.label} (${local.queue.acked}/${local.queue.pushed})`;
    } else if (name) {
      text = `${name} · ${badge.label}`;
    }

    const labelEl = h('span', { class: 'rb-recent-text' }, text);
    const actions = h('div', { class: 'rb-recent-actions' });

    if (ready) {
      const watchBtn = h('button', { class: 'rb-mini-btn is-primary', type: 'button', 'data-testid': 'recent-watch' }, 'Watch');
      watchBtn.addEventListener('click', () => void this.openClip(v));
      actions.appendChild(watchBtn);
    } else if (local?.phase === 'error') {
      const retryBtn = h('button', { class: 'rb-mini-btn', type: 'button' }, 'Retry');
      retryBtn.addEventListener('click', () => void v.upload?.retryFinalize());
      actions.appendChild(retryBtn);
    } else if (!v.upload && v.serverStatus === 'uploading' && !v.busy) {
      const recBtn = h('button', { class: 'rb-mini-btn', type: 'button' }, 'Recover');
      recBtn.addEventListener('click', () => void this.recoverFromServer(v));
      actions.appendChild(recBtn);
    }

    if (ready || badge.tone === 'err' || badge.tone === 'muted') {
      const dismissBtn = h('button', { class: 'rb-mini-x', type: 'button', 'aria-label': 'Dismiss status' }, '✕');
      dismissBtn.addEventListener('click', () => {
        this.recentClipId = null;
        this.renderRecentPill();
      });
      actions.appendChild(dismissBtn);
    }

    append(this.recentPill, dot, labelEl, actions);
  }

  private queueRender(clipId: string): void {
    this.renderQueued.add(clipId);
    if (this.renderRaf) return;
    this.renderRaf = requestAnimationFrame(() => {
      this.renderRaf = 0;
      const ids = [...this.renderQueued];
      this.renderQueued.clear();
      for (const id of ids) {
        const v = this.views.get(id);
        if (v) this.renderClip(v);
      }
      this.renderClipsButton();
      this.renderRecentPill();
    });
  }

  private renderList(): void {
    const ordered = [...this.views.values()].sort((a, b) => b.createdAtMs - a.createdAtMs);
    this.emptyNote.hidden = ordered.length > 0;
    const keep = new Set(ordered.map((v) => v.clipId));
    for (const li of [...this.list.children] as HTMLElement[]) {
      if (!keep.has(li.dataset.clip ?? '')) li.remove();
    }
    for (const v of ordered) {
      const li = this.renderClip(v);
      this.list.appendChild(li);
    }
    this.renderClipsButton();
    this.renderRecentPill();
  }

  private renderClip(v: ClipView): HTMLElement {
    let li = this.list.querySelector<HTMLElement>(`[data-clip="${CSS.escape(v.clipId)}"]`);
    if (!li) li = h('li', { class: 'rb-clip', 'data-clip': v.clipId });
    const local = v.upload
      ? { phase: v.upload.phase, queue: v.upload.queueSnap, error: v.upload.error, note: v.upload.note }
      : null;
    const badge = describeClipStatus({ local, job: v.job, serverStatus: v.serverStatus, pollIssue: v.pollIssue });
    const ready = v.job?.state === 'done';
    const a = v.result?.analytics ?? null;
    const readySummary = a
      ? summarizeAnalytics(a)
      : v.clipMeta
        ? (v.clipMeta.detection.isHold
          ? 'Timed hold'
          : v.clipMeta.detection.repCount > 0
            ? `${Math.round(v.clipMeta.detection.repCount)} rep${Math.round(v.clipMeta.detection.repCount) === 1 ? '' : 's'}`
            : 'No reps detected')
        : '';
    const when = new Date(v.createdAtMs || Date.now()).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    const name = clipDisplayName(v);
    const dur = v.durationSec ? formatClock(v.durationSec) : '';

    clear(li);
    li.dataset.state = badge.tone;
    const title = h('div', { class: 'rb-clip-title' },
      name ? `${name}` : `#${this.clipNumber(v)}`,
      name ? h('span', { class: 'rb-clip-dur' }, `#${this.clipNumber(v)}`) : null,
      dur ? h('span', { class: 'rb-clip-dur' }, dur) : null,
    );
    const sub = h('div', { class: 'rb-clip-sub' }, when, ready && readySummary ? ` · ${readySummary}` : '');
    const badgeEl = h('span', { class: `rb-badge tone-${badge.tone}`, 'data-testid': 'clip-badge' }, badge.label);
    const main = h('div', { class: 'rb-clip-main' }, title, sub);
    if (local && (local.phase === 'recording' || local.phase === 'uploading') && local.queue.pushed > 0) {
      const pct = Math.round((local.queue.acked / Math.max(1, local.queue.pushed)) * 100);
      append(main, h('div', { class: 'rb-progress', role: 'progressbar', 'aria-valuenow': String(pct), 'aria-valuemin': '0', 'aria-valuemax': '100' }, h('i', { style: `width:${pct}%` })));
    }
    const detail = v.actionError ?? badge.detail ?? v.note;
    if (detail) append(main, h('div', { class: `rb-clip-detail${v.actionError || badge.tone === 'err' ? ' is-err' : ''}` }, detail));

    const actions = h('div', { class: 'rb-clip-actions' });
    const recording = local?.phase === 'recording';
    if (ready) append(actions, h('button', { class: 'rb-btn rb-btn-primary', type: 'button', 'data-action': 'play' }, '▶ Watch'));
    if (local?.phase === 'error') {
      const label = v.upload?.queue.isTerminal ? (v.upload.queue.acked > 0 ? 'Save what uploaded' : null) : 'Retry';
      if (label) append(actions, h('button', { class: 'rb-btn', type: 'button', 'data-action': 'retry' }, label));
    }
    if (local && (local.queue.state === 'stalled' || local.queue.state === 'backoff')) {
      append(actions, h('button', { class: 'rb-btn', type: 'button', 'data-action': 'resume' }, 'Retry now'));
    }
    if (!v.upload && v.serverStatus === 'uploading' && !v.busy) {
      append(actions, h('button', { class: 'rb-btn', type: 'button', 'data-action': 'recover' }, 'Save what uploaded'));
    }
    if (v.pollIssue) append(actions, h('button', { class: 'rb-btn', type: 'button', 'data-action': 'poke' }, 'Check now'));
    if (!recording) {
      append(actions, h('button', {
        class: 'rb-btn rb-btn-ghost', type: 'button', 'data-action': 'delete', 'aria-label': 'Delete clip', disabled: v.busy === 'deleting',
      }, v.busy === 'deleting' ? 'Deleting…' : 'Delete'));
    }
    append(li, main, badgeEl, actions);
    return li;
  }

  private onListClick(ev: Event): void {
    const btn = (ev.target as HTMLElement).closest<HTMLButtonElement>('button[data-action]');
    const li = btn?.closest<HTMLElement>('[data-clip]');
    if (!btn || !li) return;
    const v = this.views.get(li.dataset.clip ?? '');
    if (!v) return;
    switch (btn.dataset.action) {
      case 'play': void this.openClip(v); break;
      case 'retry': void v.upload?.retryFinalize(); break;
      case 'resume': v.upload?.queue.resume(); break;
      case 'poke': v.watcher ? v.watcher.poke() : this.watch(v); break;
      case 'recover': void this.recoverFromServer(v); break;
      case 'delete':
        if (armConfirm(btn, 'Delete', 'Confirm?')) void this.deleteClip(v).catch(() => undefined);
        break;
    }
  }

  // -------------------------------------------------------------------------
  // Pop-up Bottom Sheets (Clips Library, Optional Tag Picker, Settings)
  // -------------------------------------------------------------------------

  private openClipsSheet(): void {
    if (this.clipsSheet) return;
    this.renderList();
    const closeBtn = h('button', { class: 'rb-icon-btn', type: 'button', 'aria-label': 'Close clips' }, '✕');
    const card = h('div', { class: 'rb-sheet-card rb-clips-sheet', 'data-testid': 'clips-sheet' },
      h('header', { class: 'rb-sheet-head' }, this.clipsSheetTitle, closeBtn),
      this.emptyNote,
      this.list,
    );
    const sheet = openSheet(card, {
      label: 'Clips library',
      onClose: () => { this.clipsSheet = null; },
    });
    this.clipsSheet = sheet;
    closeBtn.addEventListener('click', () => sheet.close());
  }

  private openTagSheet(): void {
    const closeBtn = h('button', { class: 'rb-icon-btn', type: 'button', 'aria-label': 'Close tag picker' }, '✕');
    const chipRow = (label: string, items: Array<{ key: string; label: string }>, get: () => string, set: (k: string) => void): HTMLElement => {
      const row = h('div', { class: 'rb-chiprow', role: 'group', 'aria-label': label }, h('span', { class: 'rb-chiprow-label' }, label));
      const btns = items.map((it) => {
        const b = h('button', { class: 'rb-chip', type: 'button', 'aria-pressed': String(get() === it.key), 'data-key': it.key }, it.label);
        b.addEventListener('click', () => {
          set(it.key);
          for (const x of btns) x.setAttribute('aria-pressed', String(x.dataset.key === it.key));
          this.renderTagButton();
        });
        return b;
      });
      append(row, ...btns);
      return row;
    };
    const doneBtn = h('button', { class: 'rb-btn rb-btn-primary', type: 'button' }, 'Done');
    const card = h('div', { class: 'rb-sheet-card rb-tag-sheet', 'data-testid': 'tag-sheet' },
      h('header', { class: 'rb-sheet-head' }, h('h2', null, 'Tag this lift'), closeBtn),
      h('p', { class: 'rb-muted' }, 'Optional — leave on Auto to detect the exercise automatically.'),
      chipRow('Lift', LIFT_TAGS, () => this.prefs.liftTag, (k) => { this.prefs = this.storage.savePrefs({ liftTag: k }); }),
      chipRow('Equipment', EQUIP_TAGS, () => this.prefs.equipmentTag, (k) => { this.prefs = this.storage.savePrefs({ equipmentTag: k }); }),
      h('footer', { class: 'rb-sheet-foot' }, doneBtn),
    );
    const sheet = openSheet(card, { label: 'Tag this lift' });
    closeBtn.addEventListener('click', () => sheet.close());
    doneBtn.addEventListener('click', () => sheet.close());
  }

  private openSettings(): void {
    const s = this.session;

    const autoTrimIn = h('input', {
      class: 'rb-switch',
      type: 'checkbox',
      'data-testid': 'auto-trim',
      'aria-label': 'Auto-trim dead space',
    });
    autoTrimIn.checked = this.prefs.autoTrim;
    autoTrimIn.addEventListener('change', () => {
      this.prefs = this.storage.savePrefs({ autoTrim: autoTrimIn.checked });
    });

    const nameIn = h('input', { class: 'rb-input', type: 'text', maxlength: '40', placeholder: 'e.g. Mike', value: this.prefs.displayName, autocomplete: 'nickname' });
    nameIn.addEventListener('change', () => { this.prefs = this.storage.savePrefs({ displayName: nameIn.value.trim() }); });

    const fmt = h('select', { class: 'rb-input', 'aria-label': 'Recording format', 'data-testid': 'format' },
      ...(['auto', 'mp4', 'webm'] as const).map((f) => h('option', { value: f, selected: this.prefs.format === f }, f === 'auto' ? 'Auto (best for this phone)' : f.toUpperCase())));
    fmt.addEventListener('change', () => { this.prefs = this.storage.savePrefs({ format: fmt.value as BuddyPrefs['format'] }); });
    const detected = typeof MediaRecorder !== 'undefined' && typeof MediaRecorder.isTypeSupported === 'function'
      ? pickRecorderMime((m) => MediaRecorder.isTypeSupported(m), this.prefs.format) || 'browser default'
      : 'recording unsupported';

    const originIn = h('input', { class: 'rb-input', type: 'url', placeholder: this.apiOrigin, value: this.prefs.apiOriginOverride, 'data-testid': 'api-origin' });
    const originMsg = h('small', { class: 'rb-muted' }, `Using ${this.apiOrigin}`);
    const saveOrigin = h('button', { class: 'rb-btn', type: 'button' }, 'Save & reload');
    saveOrigin.addEventListener('click', () => {
      const raw = originIn.value.trim();
      if (raw && !normalizeOrigin(raw)) {
        originMsg.textContent = 'That is not a valid http(s) address.';
        return;
      }
      this.storage.savePrefs({ apiOriginOverride: raw ? (normalizeOrigin(raw) as string) : '' });
      sheet.close();
      window.setTimeout(() => window.location.reload(), 150);
    });

    const newBtn = h('button', { class: 'rb-btn rb-btn-danger', type: 'button', 'data-testid': 'new-session' }, 'New session');
    newBtn.addEventListener('click', () => {
      if (!armConfirm(newBtn, 'New session', 'Tap again — clears this list')) return;
      sheet.close();
      void this.newSession();
    });

    const shareBtn = h('button', { class: 'rb-btn', type: 'button' }, 'Share this page');
    shareBtn.addEventListener('click', async () => {
      const url = BUDDY_PUBLIC_APP_URL;
      try {
        if (navigator.share) await navigator.share({ title: 'RackClip Buddy Cam', url });
        else {
          await navigator.clipboard.writeText(url);
          this.toast('Link copied.', 'info');
        }
      } catch (err) {
        if ((err as { name?: string })?.name !== 'AbortError') this.toast(`Couldn't share: ${describeBuddyError(err)}`, 'warn');
      }
    });

    const closeBtn = h('button', { class: 'rb-icon-btn', type: 'button', 'aria-label': 'Close settings' }, '✕');
    const card = h('div', { class: 'rb-sheet-card rb-settings', 'data-testid': 'settings-sheet' },
      h('header', { class: 'rb-sheet-head' }, h('h2', null, 'Settings'), closeBtn),
      h('label', { class: 'rb-toggle-row' },
        h('div', { class: 'rb-toggle-copy' },
          h('strong', null, 'Auto-trim dead space'),
          h('small', { class: 'rb-muted' }, 'Trims extra walk-in & walkout around your reps (off keeps the full clip).'),
        ),
        autoTrimIn,
      ),
      h('label', { class: 'rb-field' }, h('span', null, 'Your name (optional)'), nameIn, h('small', { class: 'rb-muted' }, 'Used to label new sessions.')),
      h('div', { class: 'rb-field' },
        h('span', null, 'Session'),
        h('p', { class: 'rb-session-info', 'data-testid': 'session-info' },
          s ? `${s.sessionId.slice(0, 12)}… · ${describeExpiry(s.expiresAtMs)} · ${this.views.size} clip${this.views.size === 1 ? '' : 's'}` : 'Not connected'),
        h('small', { class: 'rb-muted' }, 'Clips are kept for 7 days, then deleted automatically.'),
        newBtn,
      ),
      h('label', { class: 'rb-field' }, h('span', null, 'Recording format'), fmt, h('small', { class: 'rb-muted' }, `This browser: ${detected}${this.audioOn ? ' · sound on' : ''}`)),
      h('div', { class: 'rb-field' }, shareBtn),
      h('details', { class: 'rb-adv' },
        h('summary', null, 'Advanced'),
        h('label', { class: 'rb-field' }, h('span', null, 'Server address'), originIn, originMsg, saveOrigin),
      ),
      h('p', { class: 'rb-muted rb-foot' }, 'RackClip Buddy Cam beta · footage is analyzed on a private server and never shared.'),
    );
    const sheet = openSheet(card, { label: 'Settings' });
    closeBtn.addEventListener('click', () => sheet.close());
  }

  // -------------------------------------------------------------------------
  // Banners & toasts
  // -------------------------------------------------------------------------

  private banner(id: string, tone: Tone, text: string, action?: { label: string; run: () => void }): void {
    this.clearBanner(id);
    const el = h('div', { class: `rb-banner tone-${tone}`, 'data-banner': id, role: tone === 'error' ? 'alert' : 'status' }, h('span', null, text));
    if (action) {
      const b = h('button', { class: 'rb-mini-btn', type: 'button' }, action.label);
      b.addEventListener('click', () => action.run());
      el.appendChild(b);
    }
    this.banners.appendChild(el);
  }

  private clearBanner(id: string): void {
    this.banners.querySelector(`[data-banner="${id}"]`)?.remove();
  }

  private toast(text: string, tone: Tone): void {
    this.toastEl.textContent = text;
    this.toastEl.dataset.tone = tone;
    this.toastEl.hidden = false;
    clearTimeout(this.toastTimer);
    this.toastTimer = window.setTimeout(() => { this.toastEl.hidden = true; }, tone === 'error' ? 7_000 : 4_000);
  }
}

function start(): void {
  const root = document.getElementById('app');
  if (!root) throw new Error('RackClip Buddy: #app root missing');
  const app = new BuddyApp(root);
  app.boot();
  (window as unknown as { __rackclipBuddy?: BuddyApp }).__rackclipBuddy = app;
}

window.addEventListener('error', (ev) => console.error('[buddy] uncaught', ev.error ?? ev.message));
window.addEventListener('unhandledrejection', (ev) => console.error('[buddy] unhandled rejection', ev.reason));

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
else start();
