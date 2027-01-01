// UI controller that binds one <video> to the shared RackClip bar-path overlay + on-demand RackEngine fetch.
// Used by the single-clip player and both Compare panes so behaviour stays identical everywhere.

import { attachBarPathOverlay, type BarPathOverlay, type BarPathOverlayStatus } from '../../rackclip/barPathOverlay';
import { barPathEligibility, ensureBarPath, type BarPathResult } from '../../lifts/rackClipBridge';
import { lifts } from '../../lifts/store';
import type { VideoMeta } from '../../lifts/types';
import { toast } from './kit';

export type BarPathUiStatus = 'off' | 'loading' | 'ready' | 'empty' | 'hold' | 'no-source' | 'error' | 'stale';

export interface BarPathUiState {
  on: boolean;
  busy: boolean;
  status: BarPathUiStatus;
  message: string;
}

const MESSAGES: Record<Exclude<BarPathUiStatus, 'off' | 'loading' | 'ready' | 'error'>, string> = {
  empty: 'No bar path found for this clip',
  hold: 'Holds have no bar path',
  'no-source': 'Bar path needs a Gym Cam clip on OptiPlex',
  stale: 'Bar path is out of date for this trimmed clip',
};

/** Whether a Bar Path toggle should be offered for this clip at all (static holds / local-only clips → no). */
export function offerBarPath(vm: VideoMeta | null | undefined): boolean {
  if (!vm || vm.guest) return false;
  return barPathEligibility(lifts.videos.get(vm.id) ?? vm, lifts.exOrStub(vm.exId)).ok;
}

export class BarPathController {
  private overlay: BarPathOverlay | null = null;
  private clip: VideoMeta | null = null;
  private gen = 0;
  private destroyed = false;
  private readonly staleRetried = new Set<string>();
  state: BarPathUiState = { on: false, busy: false, status: 'off', message: '' };

  constructor(
    private readonly video: HTMLVideoElement,
    private readonly opts: { label?: string; onChange?: (s: BarPathUiState) => void; quietStart?: boolean } = {},
  ) {}

  /** Current clip id (or `''`), so callers can cheaply detect angle / selection changes. */
  get clipId(): string {
    return this.clip?.id ?? '';
  }

  toggle(vm: VideoMeta | null): void {
    if (this.state.on) this.hide();
    else this.show(vm);
  }

  show(vm: VideoMeta | null): void {
    if (this.destroyed) return;
    this.ensureOverlay().setVisible(true);
    this.set({ on: true });
    this.clip = null;
    this.setClip(vm);
  }

  hide(): void {
    this.gen++;
    this.overlay?.setVisible(false);
    this.set({ on: false, busy: false, status: 'off', message: '' });
  }

  /** Point the overlay at another clip (angle switch / Compare re-pick). No-op when unchanged or toggled off. */
  setClip(vm: VideoMeta | null): void {
    if (this.destroyed || !this.state.on) {
      this.clip = vm;
      return;
    }
    if ((vm?.id ?? '') === this.clipId && this.state.status !== 'off') return;
    this.clip = vm;
    void this.load(vm, false);
  }

  /** Re-read reps after analytics sync (REP SYNC upgrades) without refetching. */
  refreshReps(): void {
    if (!this.state.on || !this.clip) return;
    const latest = lifts.videos.get(this.clip.id);
    if (latest?.analytics && Array.isArray(latest.analytics.barPath)) this.apply(latest.analytics);
  }

  destroy(): void {
    this.destroyed = true;
    this.gen++;
    this.overlay?.destroy();
    this.overlay = null;
  }

  // ---------------------------------------------------------------------------

  private ensureOverlay(): BarPathOverlay {
    if (!this.overlay) {
      this.overlay = attachBarPathOverlay(this.video, {
        onStatus: (s) => this.onOverlayStatus(s),
      });
    }
    return this.overlay;
  }

  private set(patch: Partial<BarPathUiState>): void {
    this.state = { ...this.state, ...patch };
    this.opts.onChange?.(this.state);
  }

  private say(msg: string): void {
    toast(this.opts.label ? `${this.opts.label}: ${msg}` : msg);
  }

  private apply(an: NonNullable<VideoMeta['analytics']>): void {
    const plan = this.ensureOverlay().setData({ barPath: an.barPath, reps: an.reps, mode: an.mode, clipDurSec: an.clipDurSec ?? null });
    if (plan.status === 'ready') this.set({ busy: false, status: 'ready', message: '' });
    else if (plan.status === 'hold') this.set({ busy: false, status: 'hold', message: MESSAGES.hold });
    else this.set({ busy: false, status: 'empty', message: MESSAGES.empty });
  }

  private async load(vm: VideoMeta | null, force: boolean): Promise<void> {
    const g = ++this.gen;
    const ov = this.ensureOverlay();
    if (!vm) {
      ov.setData(null);
      this.set({ busy: false, status: 'no-source', message: 'Bar path is only available on saved clips' });
      return;
    }
    const latest = lifts.videos.get(vm.id) ?? vm;
    const cachedHit = !force && Array.isArray(latest.analytics?.barPath);
    if (!cachedHit) {
      ov.setData(null);
      this.set({ busy: true, status: 'loading', message: 'Tracing bar path on OptiPlex…' });
      if (!this.opts.quietStart) this.say('Tracing bar path on OptiPlex…');
    }
    const res: BarPathResult = await ensureBarPath(latest, { force });
    if (g !== this.gen || this.destroyed || !this.state.on) return;
    switch (res.status) {
      case 'ready':
      case 'empty':
        this.apply(res.analytics);
        if (res.status === 'empty') this.say(MESSAGES.empty);
        return;
      case 'hold':
      case 'no-source':
        ov.setData(res.status === 'hold' ? { mode: 'hold' } : null);
        this.set({ busy: false, status: res.status, message: MESSAGES[res.status] });
        this.say(MESSAGES[res.status]);
        return;
      case 'error':
        ov.setData(null);
        this.set({ busy: false, status: 'error', message: res.message });
        this.say(`Bar path unavailable · ${res.message}`);
        return;
    }
  }

  private onOverlayStatus(s: BarPathOverlayStatus): void {
    if (s !== 'stale' || !this.clip || this.destroyed) return;
    const id = this.clip.id;
    if (!this.staleRetried.has(id)) {
      // The playing MP4 no longer matches the analyzed duration (re-trimmed): refetch once against the new file.
      this.staleRetried.add(id);
      void this.load(this.clip, true);
      return;
    }
    this.set({ busy: false, status: 'stale', message: MESSAGES.stale });
    this.say(MESSAGES.stale);
  }
}
