// Camera access, MediaRecorder MIME probing, the progressive recorder wrapper, and the screen wake lock.

export const RECORDER_MIME_CANDIDATES = [
  'video/mp4;codecs=avc1',
  'video/mp4',
  'video/webm;codecs=vp9',
  'video/webm;codecs=vp8',
  'video/webm',
] as const;

export type RecorderFormatPref = 'auto' | 'mp4' | 'webm';

/**
 * First supported MIME in the locked probe order (MP4/H.264 first so iOS Safari + Chrome 126+ skip a VP9 decode
 * on the server). `pref` narrows to one container family. Returns '' when nothing probes true (browser default).
 */
export function pickRecorderMime(
  isTypeSupported: ((mime: string) => boolean) | undefined,
  pref: RecorderFormatPref = 'auto',
): string {
  if (typeof isTypeSupported !== 'function') return '';
  const list = RECORDER_MIME_CANDIDATES.filter((m) => pref === 'auto' || m.startsWith(`video/${pref}`));
  for (const m of list) {
    let ok = false;
    try {
      ok = isTypeSupported(m) === true;
    } catch (err) {
      console.warn(`[buddy] isTypeSupported(${m}) threw`, err);
    }
    if (ok) return m;
  }
  return '';
}

/** `video/webm;codecs=vp8,opus` -> `video/webm`. */
export const baseMime = (m: string): string => String(m || '').split(';', 1)[0].trim().toLowerCase();

export function buildMediaConstraints(withAudio: boolean, facing: 'environment' | 'user' = 'environment', relaxed = false): MediaStreamConstraints {
  const video: MediaTrackConstraints = relaxed
    ? { facingMode: { ideal: facing } }
    : { facingMode: { ideal: facing }, width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30 } };
  return { video, audio: withAudio };
}

export type CameraErrorKind = 'insecure' | 'unsupported' | 'denied' | 'notfound' | 'busy' | 'unknown';

export class CameraError extends Error {
  readonly kind: CameraErrorKind;
  constructor(kind: CameraErrorKind, message: string, cause?: unknown) {
    super(message);
    this.name = 'CameraError';
    this.kind = kind;
    if (cause !== undefined) (this as { cause?: unknown }).cause = cause;
  }
}

/** Plain-English, actionable camera failure text. */
export function classifyCameraError(err: unknown): CameraError {
  if (err instanceof CameraError) return err;
  const name = (err as { name?: string } | null)?.name ?? '';
  switch (name) {
    case 'NotAllowedError':
    case 'PermissionDeniedError':
      return new CameraError('denied', 'Camera access is blocked. Tap the camera/lock icon in the address bar, allow Camera, then tap Start camera again.', err);
    case 'SecurityError':
      return new CameraError('insecure', 'This browser only allows the camera on a secure (https://) page.', err);
    case 'NotFoundError':
    case 'DevicesNotFoundError':
    case 'OverconstrainedError':
      return new CameraError('notfound', 'No usable camera was found on this device.', err);
    case 'NotReadableError':
    case 'TrackStartError':
    case 'AbortError':
      return new CameraError('busy', 'The camera is busy in another app or tab. Close it there and tap Start camera again.', err);
    default:
      return new CameraError('unknown', `Camera failed to start (${name || (err instanceof Error ? err.message : String(err))}).`, err);
  }
}

export interface OpenedCamera {
  stream: MediaStream;
  audio: boolean;
  /** Set when we fell back to video-only (e.g. microphone blocked). */
  audioNote: string | null;
}

const MIC_FALLBACK_ERRORS = new Set(['NotAllowedError', 'PermissionDeniedError', 'NotFoundError', 'NotReadableError', 'OverconstrainedError']);

/**
 * Opens the rear camera (720p30 ideal) with audio; falls back to video-only if the mic is blocked/missing,
 * and to relaxed constraints if the device rejects 1280×720.
 */
export async function openCameraStream(
  md: Pick<MediaDevices, 'getUserMedia'> | undefined,
  secure: boolean,
  facing: 'environment' | 'user' = 'environment',
): Promise<OpenedCamera> {
  if (!secure) throw new CameraError('insecure', 'The camera only works on a secure (https://) page.');
  if (!md || typeof md.getUserMedia !== 'function') {
    throw new CameraError('unsupported', 'This browser cannot open the camera. Use Safari (iOS 14.3+) or Chrome.');
  }
  try {
    return { stream: await md.getUserMedia(buildMediaConstraints(true, facing)), audio: true, audioNote: null };
  } catch (first) {
    const name = (first as { name?: string } | null)?.name ?? '';
    if (!MIC_FALLBACK_ERRORS.has(name)) throw classifyCameraError(first);
    const relaxed = name === 'OverconstrainedError';
    try {
      const stream = await md.getUserMedia(buildMediaConstraints(relaxed, facing, relaxed));
      const audio = relaxed && stream.getAudioTracks().length > 0;
      return { stream, audio, audioNote: audio ? null : 'Microphone unavailable — recording without sound.' };
    } catch (second) {
      if (relaxed) {
        // Relaxed video+audio failed too: last attempt video-only relaxed.
        try {
          const stream = await md.getUserMedia(buildMediaConstraints(false, facing, true));
          return { stream, audio: false, audioNote: 'Microphone unavailable — recording without sound.' };
        } catch (third) {
          throw classifyCameraError(third);
        }
      }
      throw classifyCameraError(second);
    }
  }
}

export function stopStream(stream: MediaStream | null | undefined): void {
  if (!stream) return;
  for (const t of stream.getTracks()) {
    try {
      t.stop();
    } catch (err) {
      console.warn('[buddy] track.stop failed', err);
    }
  }
}

// ---------------------------------------------------------------------------
// MediaRecorder wrapper
// ---------------------------------------------------------------------------

export interface RecorderLike {
  readonly state: 'inactive' | 'recording' | 'paused';
  readonly mimeType: string;
  ondataavailable: ((ev: { data: Blob }) => void) | null;
  onstop: (() => void) | null;
  onerror: ((ev: unknown) => void) | null;
  start(timeslice?: number): void;
  stop(): void;
}

export type RecorderFactory = (stream: MediaStream, opts: MediaRecorderOptions) => RecorderLike;

export const browserRecorderFactory: RecorderFactory = (stream, opts) =>
  new MediaRecorder(stream, opts) as unknown as RecorderLike;

export interface BuddyRecorderOptions {
  mime: string;
  videoBitsPerSecond: number;
  timesliceMs: number;
  factory?: RecorderFactory;
  now?: () => number;
  onChunk: (blob: Blob) => void;
  onError?: (err: unknown) => void;
  /** Safety net: resolve stop() even if a browser never fires `stop` (ms, default 4000). */
  stopTimeoutMs?: number;
}

export class BuddyRecorder {
  private rec: RecorderLike | null = null;
  private started = false;
  private startedAtMs = 0;
  private stoppedAtMs = 0;
  private stoppedSet = false;
  private stopPromise: Promise<void> | null = null;
  private readonly now: () => number;

  constructor(private readonly stream: MediaStream, private readonly o: BuddyRecorderOptions) {
    this.now = o.now ?? (() => Date.now());
  }

  get mimeType(): string {
    return this.rec?.mimeType || this.o.mime || '';
  }

  get elapsedSec(): number {
    if (!this.started) return 0;
    return Math.max(0, ((this.stoppedSet ? this.stoppedAtMs : this.now()) - this.startedAtMs) / 1000);
  }

  private markStopped(): void {
    if (this.stoppedSet) return;
    this.stoppedSet = true;
    this.stoppedAtMs = this.now();
  }

  get active(): boolean {
    return !!this.rec && this.rec.state !== 'inactive';
  }

  /** Starts recording; returns the actual container MIME. Retries without options if the browser rejects them. */
  start(): string {
    if (this.rec) throw new Error('BuddyRecorder already started');
    const factory = this.o.factory ?? browserRecorderFactory;
    const opts: MediaRecorderOptions = { videoBitsPerSecond: this.o.videoBitsPerSecond };
    if (this.o.mime) opts.mimeType = this.o.mime;
    let rec: RecorderLike;
    try {
      rec = factory(this.stream, opts);
    } catch (err) {
      console.warn('[buddy] MediaRecorder rejected options — retrying with browser defaults', err);
      rec = factory(this.stream, {});
    }
    rec.ondataavailable = (ev) => {
      if (ev?.data && ev.data.size > 0) this.o.onChunk(ev.data);
    };
    rec.onerror = (ev) => this.o.onError?.((ev as { error?: unknown })?.error ?? ev);
    this.rec = rec;
    rec.start(this.o.timesliceMs);
    this.startedAtMs = this.now();
    this.started = true;
    return rec.mimeType || this.o.mime || '';
  }

  /** Idempotent: flushes the final slice (`dataavailable` precedes `stop`) and resolves after `stop`. */
  stop(): Promise<void> {
    if (this.stopPromise) return this.stopPromise;
    const rec = this.rec;
    this.stopPromise = new Promise<void>((resolve) => {
      if (!rec || rec.state === 'inactive') {
        this.markStopped();
        resolve();
        return;
      }
      let done = false;
      const finish = (): void => {
        if (done) return;
        done = true;
        clearTimeout(timer);
        this.markStopped();
        resolve();
      };
      const timer = setTimeout(() => {
        console.warn('[buddy] MediaRecorder never fired stop — continuing with the chunks we have');
        finish();
      }, this.o.stopTimeoutMs ?? 4_000);
      rec.onstop = finish;
      this.markStopped();
      try {
        rec.stop();
      } catch (err) {
        console.warn('[buddy] MediaRecorder.stop threw', err);
        finish();
      }
    });
    return this.stopPromise;
  }
}

// ---------------------------------------------------------------------------
// Screen Wake Lock (keeps the phone awake while the camera is live / recording)
// ---------------------------------------------------------------------------

interface WakeLockSentinelLike { released: boolean; release(): Promise<void>; addEventListener?(t: 'release', cb: () => void): void }
interface WakeLockNav { wakeLock?: { request(type: 'screen'): Promise<WakeLockSentinelLike> } }
interface VisibilityDoc { visibilityState: string; addEventListener(t: 'visibilitychange', cb: () => void): void; removeEventListener(t: 'visibilitychange', cb: () => void): void }

export class WakeLockKeeper {
  private sentinel: WakeLockSentinelLike | null = null;
  private wanted = false;
  private acquiring: Promise<void> | null = null;
  private readonly onVis = (): void => {
    if (this.wanted && this.doc.visibilityState === 'visible') void this.acquire();
  };

  constructor(private readonly nav: WakeLockNav, private readonly doc: VisibilityDoc) {
    doc.addEventListener('visibilitychange', this.onVis);
  }

  get supported(): boolean { return !!this.nav.wakeLock; }
  get held(): boolean { return !!this.sentinel && !this.sentinel.released; }

  async enable(): Promise<void> {
    this.wanted = true;
    await this.acquire();
  }

  async disable(): Promise<void> {
    this.wanted = false;
    const s = this.sentinel;
    this.sentinel = null;
    if (s && !s.released) {
      try {
        await s.release();
      } catch (err) {
        console.warn('[buddy] wake lock release failed', err);
      }
    }
  }

  destroy(): void {
    this.doc.removeEventListener('visibilitychange', this.onVis);
    void this.disable();
  }

  private acquire(): Promise<void> {
    // In-flight guard: enable() + a visibilitychange at once must not mint two sentinels (one would leak).
    if (!this.acquiring) this.acquiring = this.doAcquire().finally(() => { this.acquiring = null; });
    return this.acquiring;
  }

  private async doAcquire(): Promise<void> {
    if (!this.nav.wakeLock || this.held || this.doc.visibilityState !== 'visible') return;
    try {
      const s = await this.nav.wakeLock.request('screen');
      if (!this.wanted) {
        await s.release();
        return;
      }
      this.sentinel = s;
    } catch (err) {
      // Low battery mode / permissions policy: not fatal, but never silent.
      console.warn('[buddy] screen wake lock unavailable', err);
    }
  }
}
