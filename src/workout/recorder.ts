import { HR_MATCH_MS, acsmTreadmillKcalPerMin, bikeFrame, bikeFresh, hrAtTime, hrBeat, live } from '../ble/telemetry';
import { beginPolarSession, finishPolarSession } from '../ble/polarDiag';
import { gpsFix } from './gps';
import { pandolfKcalPerMin } from '../domain/ruckHud';
import type { NativeBikeBucket, NativeTelemetryBatch } from '../native/service';
import { putMeta, putSample, putSamples, replaceSamples } from '../store/db';
import type { Equipment, Sample, WorkoutMeta } from '../types';
import { Z5_HR_FRAC } from '../ui/hr';

/**
 * Compacts a 1 Hz sample stream down to `targetSec` seconds by dropping longest idle gaps
 * (`hr <= 30 && w === 0`, preferring later gaps on ties) before truncating trailing active samples,
 * then re-indexing `t = 0..n-1`.
 */
function compactKeepMask(samples: Sample[], targetSec: number): Uint8Array | null {
  const keep = Math.max(0, Math.floor(targetSec));
  if (samples.length <= keep) return null;
  const drop = new Uint8Array(samples.length);
  if (keep === 0) {
    drop.fill(1);
    return drop;
  }
  const runs: { start: number; len: number }[] = [];
  for (let i = 0; i < samples.length; ) {
    if (samples[i].hr <= 30 && samples[i].w === 0 && (samples[i].spd ?? 0) === 0) {
      let j = i + 1;
      while (j < samples.length && samples[j].hr <= 30 && samples[j].w === 0 && (samples[j].spd ?? 0) === 0) j++;
      runs.push({ start: i, len: j - i });
      i = j;
    } else {
      i++;
    }
  }
  runs.sort((a, b) => b.len - a.len || b.start - a.start);
  let toDrop = samples.length - keep;
  for (const run of runs) {
    if (toDrop <= 0) break;
    const take = Math.min(toDrop, run.len);
    for (let i = run.start + run.len - take; i < run.start + run.len; i++) drop[i] = 1;
    toDrop -= take;
  }
  if (toDrop > 0) {
    for (let i = samples.length - 1; i >= 0 && toDrop > 0; i--) {
      if (!drop[i]) {
        drop[i] = 1;
        toDrop--;
      }
    }
  }
  return drop;
}

export function compactSamplesToDuration(samples: Sample[], targetSec: number): Sample[] {
  const drop = compactKeepMask(samples, targetSec);
  if (!drop) return samples;
  const kept = samples.filter((_, i) => !drop[i]);
  return kept.map((s, idx) => (s.t === idx ? s : { ...s, t: idx }));
}

/**
 * 1 Hz session recorder. Accumulates the 5 Hz bike frames and records the per-second mean (so sprint
 * peaks and kJ are faithful), persists each second to IndexedDB for crash recovery, and tracks the
 * stats shown on the summary screen.
 */
export class Recorder {
  readonly meta: WorkoutMeta;
  readonly samples: Sample[] = [];

  private nextT = 0;
  private wSum = 0;
  private cadSum = 0;
  private spdSum = 0;
  private incSum = 0;
  private frames = 0;
  private accDist = 0;
  private accKcal = 0;
  private lastRawDist: number | null = null;
  private lastRawKcal: number | null = null;
  private kjAcc = 0;
  private wTotal = 0;
  private hrTotal = 0;
  private hrCount = 0;
  /** Seconds at or above 90% HRmax (the "Z5 bank", aligned with Intervals.icu Z5 / T@VO2max). */
  z5Seconds = 0;
  lastDist = 0;
  lastKcal = 0;
  /** Optional GPS source (outdoor ruck / outdoor run): position + cumulative metres + optional speed (m/s) for each 1 Hz sample. */
  gpsSource: ((now: number) => { lat: number; lon: number; alt: number | null; dist: number; fresh: boolean; speedMs?: number } | null) | null = null;
  /** Optional body mass (kg) used when estimating outdoor GPS running kcal. */
  gpsWeightKg = 88.5;
  /** Optional prescribed-pace source (manual / hotel treadmill): resolves target km/h, incline %, and weightKg at `tSec`. */
  manualPaceSource: ((tSec: number) => { spdKmh: number; inclinePct: number; weightKg: number } | null) | null = null;
  /** Fires when `tick()` jumps >= 3s (e.g. WebView thawed after backgrounding) so native telemetry can back-fill. */
  onGapDetected: ((gapStartEpochMs: number) => void) | null = null;
  /** In-process wall-clock timestamp cache across pause/resume reconstructions so prior pauses never shift timestamps. */
  private static readonly sessionTimes = new Map<string, number[]>();

  private sampleTimes: number[] = [];
  private backfilled = new Set<number>();
  private pendingWrites = new Set<Promise<void>>();

  private trackWrite(p: Promise<void> | undefined): void {
    if (!p || typeof (p as PromiseLike<void>).then !== 'function') return;
    const tracked = p.catch((e) => {
      console.warn('[recorder] IDB write failed', e);
    });
    this.pendingWrites.add(tracked);
    void tracked.finally(() => {
      this.pendingWrites.delete(tracked);
    });
  }

  /** Awaits every pending IDB sample/metadata write queued by this Recorder. */
  async flush(): Promise<void> {
    while (this.pendingWrites.size > 0) {
      await Promise.all([...this.pendingWrites]);
    }
  }

  constructor(
    id: string, equipment: Equipment, programId: string, name: string, eventId: number | null,
    private readonly hrMax: number,
    /** Continue a recording that was interrupted (app killed mid-workout) instead of starting a new one. */
    resumeFrom?: { meta: WorkoutMeta; samples: Sample[] },
    planSlot: string | null = null,
    private readonly persist = true,
  ) {
    if (resumeFrom) {
      this.meta = { ...resumeFrom.meta };
      this.samples.push(...resumeFrom.samples);
      const cached = Recorder.sessionTimes.get(this.meta.id);
      const expectedEndMs = this.meta.startEpochMs + this.samples.length * 1000;
      const hadPriorPauseOrDelay = Math.abs(Date.now() - expectedEndMs) > 15_000;
      for (let i = 0; i < this.samples.length; i++) {
        if (cached && cached[i] > 0) {
          this.sampleTimes[i] = cached[i];
        } else if (!hadPriorPauseOrDelay) {
          this.sampleTimes[i] = this.meta.startEpochMs + i * 1000;
        } else {
          // Unknown wall-clock epoch across a cold restart after prior pauses: mark 0 so native
          // backfill never misaligns historical samples against post-resume HR beats.
          this.sampleTimes[i] = 0;
        }
      }
      Recorder.sessionTimes.set(this.meta.id, this.sampleTimes);
      this.recomputeFromSamples();
      if (this.persist) beginPolarSession(this.meta);
      return;
    }
    this.meta = {
      id, equipment, programId, name, startEpochMs: Date.now(), status: 'active', seconds: 0, kj: 0,
      avgW: 0, maxW: 0, avgHr: 0, maxHr: 0, rpe: null, eventId,
      ...(planSlot ? { planSlot } : {}),
      upload: 'none', patched: false,
      activityId: null, lastError: null,
    };
    Recorder.sessionTimes.set(this.meta.id, this.sampleTimes);
    if (this.persist) {
      beginPolarSession(this.meta);
      this.trackWrite(putMeta(this.meta));
    }
  }

  get kj(): number { return this.kjAcc; }
  get avgW(): number { return this.nextT ? this.wTotal / this.nextT : 0; }
  get avgHr(): number { return this.hrCount ? this.hrTotal / this.hrCount : 0; }

  private accumulateBikeTotals(): void {
    if (this.lastRawDist == null || this.lastRawKcal == null) {
      this.lastRawDist = live.dist;
      this.lastRawKcal = live.kcal;
      return;
    }
    const dDist = live.dist >= this.lastRawDist ? live.dist - this.lastRawDist : live.dist;
    const dKcal = live.kcal >= this.lastRawKcal ? live.kcal - this.lastRawKcal : live.kcal;
    if (dDist > 0) this.accDist += dDist;
    if (dKcal > 0) this.accKcal += dKcal;
    this.lastRawDist = live.dist;
    this.lastRawKcal = live.kcal;
  }

  /** Call for every bike/treadmill frame while running. */
  onFrame(): void {
    if (this.manualPaceSource || this.gpsSource) return;
    this.accumulateBikeTotals();
    this.wSum += live.w;
    this.cadSum += live.cad;
    this.spdSum += live.spd;
    this.incSum += live.incline;
    this.frames++;
  }

  /**
   * Drive the recorder from the sensors instead of a UI timer. Android throttles WebView timers once the
   * app is in the background (switching to Boostcamp, screen off), but BLE callbacks keep arriving, so
   * every heart-rate beat / bike frame advances the recording. `drive` returns the current active
   * elapsed seconds, or null while not running. Returns an unsubscribe function.
   */
  attach(drive: () => { elapsed: number; targetRpm: number } | null): () => void {
    const run = (): void => {
      const d = drive();
      if (d) this.tick(d.elapsed, d.targetRpm);
    };
    const offs = [hrBeat.on(run), bikeFrame.on(run), gpsFix.on(run)];
    return () => offs.forEach((off) => off());
  }

  private recomputeFromSamples(): void {
    this.wTotal = 0;
    this.kjAcc = 0;
    this.hrTotal = 0;
    this.hrCount = 0;
    this.z5Seconds = 0;
    this.meta.maxW = 0;
    this.meta.maxHr = 0;
    for (const s of this.samples) {
      this.wTotal += s.w;
      this.kjAcc += s.w / 1000;
      this.meta.maxW = Math.max(this.meta.maxW, s.w);
      if (s.hr > 0) {
        this.hrTotal += s.hr;
        this.hrCount++;
        this.meta.maxHr = Math.max(this.meta.maxHr, s.hr);
        if (s.hr >= Z5_HR_FRAC * this.hrMax) this.z5Seconds++;
      }
    }
    const tail = this.samples[this.samples.length - 1];
    this.accDist = tail ? tail.dist : 0;
    this.accKcal = tail ? tail.kcal : 0;
    this.lastDist = this.accDist;
    this.lastKcal = this.accKcal;
    this.nextT = this.samples.length;
  }

  /**
   * Compacts recorded samples down to `targetSec` (dropping longest idle gaps first)
   * and recalculates live stats/aggregates.
   */
  trimTo(targetSec: number): boolean {
    const drop = compactKeepMask(this.samples, targetSec);
    if (!drop) return false;
    const nextSamples: Sample[] = [];
    const nextTimes: number[] = [];
    for (let i = 0; i < this.samples.length; i++) {
      if (drop[i]) continue;
      const s = this.samples[i];
      const idx = nextSamples.length;
      nextSamples.push(s.t === idx ? s : { ...s, t: idx });
      nextTimes.push(this.sampleTimes[i] ?? 0);
    }
    this.samples.length = 0;
    this.samples.push(...nextSamples);
    this.backfilled.clear();
    this.sampleTimes = nextTimes;
    Recorder.sessionTimes.set(this.meta.id, this.sampleTimes);
    this.recomputeFromSamples();
    this.meta.seconds = this.samples.length;
    if (this.persist) {
      this.trackWrite(replaceSamples(this.meta.id, this.samples));
      this.trackWrite(putMeta(this.meta, false));
    }
    return true;
  }

  /**
   * Fills every second up to `elapsed`. Heart rate comes from the beat nearest to that second's wall
   * time, so a late call back-fills real data, and a stretch with no beats records 0 (a gap) rather than
   * smearing the current value backwards.
   */
  tick(elapsed: number, targetRpm: number, now = Date.now()): void {
    const bike = bikeFresh(now);
    if (bike && !this.manualPaceSource && !this.gpsSource) this.accumulateBikeTotals();
    if (this.manualPaceSource || this.gpsSource) {
      this.lastRawDist = null;
      this.lastRawKcal = null;
    }
    const endT = Math.floor(elapsed);
    const gapLen = endT - this.nextT + 1;
    const isGap = gapLen >= 3;
    const firstGapEpochMs = now - (elapsed - this.nextT) * 1000;
    const batch: Sample[] = [];
    while (this.nextT <= endT) {
      const tEpochMs = now - (elapsed - this.nextT) * 1000;
      this.sampleTimes[this.nextT] = tEpochMs;
      const isBackfillSec = isGap && this.nextT < endT;
      if (isBackfillSec) this.backfilled.add(this.nextT);
      const hr = hrAtTime(tEpochMs);
      // Avoid stamping one latest live GPS coordinate onto every backfilled second during background gaps.
      const g = !isBackfillSec && this.gpsSource ? this.gpsSource(now) : null;
      const isGpsRun = this.meta.equipment === 'treadmill' && !!this.gpsSource;
      const mp = !isGpsRun && this.meta.equipment === 'treadmill' && this.manualPaceSource
        ? this.manualPaceSource(this.nextT)
        : null;

      let w = this.frames && bike ? this.wSum / this.frames : bike ? live.w : 0;
      let cad = this.frames && bike ? this.cadSum / this.frames : bike ? live.cad : 0;
      let spd: number | undefined;
      let inc: number | undefined;
      let dist = g ? g.dist : this.accDist;
      let kcal = this.accKcal;

      if (isGpsRun) {
        w = 0;
        cad = 0;
        this.accDist = Math.max(this.accDist, dist);
        const deltaDist = Math.max(0, dist - this.lastDist);
        const gapSecs = isGap && !isBackfillSec ? Math.max(1, Math.min(gapLen, 300)) : 1;
        const spdKmh = g && g.fresh
          ? (g.speedMs != null && g.speedMs > 0 ? g.speedMs * 3.6 : (deltaDist / gapSecs) * 3.6)
          : 0;
        spd = Math.max(0, spdKmh);
        if (spd > 0.2) {
          this.accKcal += (acsmTreadmillKcalPerMin(spd, 0, this.gpsWeightKg) * gapSecs) / 60;
        }
        kcal = this.accKcal;
      } else if (mp) {
        w = 0;
        cad = 0;
        const spdKmh = Math.max(0, mp.spdKmh);
        const incPct = Number.isFinite(mp.inclinePct) ? mp.inclinePct : 0;
        if (spdKmh > 0.2) {
          this.accDist += spdKmh / 3.6;
          this.accKcal += acsmTreadmillKcalPerMin(spdKmh, incPct, mp.weightKg) / 60;
        }
        dist = this.accDist;
        kcal = this.accKcal;
        spd = spdKmh;
        inc = incPct;
      } else if (this.meta.equipment === 'treadmill') {
        spd = this.frames && bike ? this.spdSum / this.frames : bike ? live.spd : 0;
        inc = this.frames && bike ? this.incSum / this.frames : bike ? live.incline : 0;
      }

      this.lastDist = dist;
      this.lastKcal = kcal;
      const s: Sample = {
        t: this.nextT, w, cad, hr, dist, kcal, tr: targetRpm,
        ...(spd !== undefined ? { spd: Math.round(spd * 100) / 100 } : {}),
        ...(inc !== undefined ? { inc: Math.round(inc * 10) / 10 } : {}),
        ...(g && g.fresh ? { lat: g.lat, lon: g.lon, ...(g.alt != null ? { alt: g.alt } : {}) } : {}),
      };
      this.samples.push(s);
      batch.push(s);

      this.kjAcc += w / 1000;
      this.wTotal += w;
      this.meta.maxW = Math.max(this.meta.maxW, w);
      if (hr > 0) {
        this.hrTotal += hr;
        this.hrCount++;
        this.meta.maxHr = Math.max(this.meta.maxHr, hr);
        if (hr >= Z5_HR_FRAC * this.hrMax) this.z5Seconds++;
      }
      this.wSum = this.cadSum = this.spdSum = this.incSum = 0;
      this.frames = 0;
      this.nextT++;
    }
    if (this.persist) {
      if (batch.length === 1) this.trackWrite(putSample(this.meta.id, batch[0]));
      else if (batch.length > 1) this.trackWrite(putSamples(this.meta.id, batch));
    }
    if (isGap && this.onGapDetected) {
      this.onGapDetected(firstGapEpochMs);
    }
  }

  /**
   * Patches any background-throttled HR=0 or frozen-machine samples using the native Java BLE ring
   * buffer, smoothly re-integrating distance/kcal and updating live session stats.
   */
  applyNativeTelemetry(batch: NativeTelemetryBatch, weightKg = 88.5, packKg = 0): number {
    if (!this.samples.length) return 0;
    const hrPts = batch.hr.filter((p) => p.hr > 0 && Number.isFinite(p.at)).sort((a, b) => a.at - b.at);
    const bikeBySec = new Map<number, NativeBikeBucket>();
    for (const b of batch.bike) {
      if (b.secMs > 0) bikeBySec.set(Math.floor(b.secMs / 1000), b);
    }
    if (!hrPts.length && !bikeBySec.size) return 0;

    const findNearestHr = (atMs: number): number => {
      if (!hrPts.length) return 0;
      let lo = 0;
      let hi = hrPts.length - 1;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (hrPts[mid].at < atMs) lo = mid + 1;
        else hi = mid;
      }
      let best: { at: number; hr: number } | null = null;
      for (const idx of [lo - 1, lo]) {
        const p = hrPts[idx];
        if (p && (!best || Math.abs(p.at - atMs) < Math.abs(best.at - atMs))) best = p;
      }
      return best && Math.abs(best.at - atMs) <= HR_MATCH_MS ? best.hr : 0;
    };

    const findBikeBucket = (atMs: number): NativeBikeBucket | undefined => {
      const sec = Math.floor(atMs / 1000);
      return bikeBySec.get(sec) ?? bikeBySec.get(sec - 1) ?? bikeBySec.get(sec + 1);
    };

    const earliestNativeMs = Math.min(
      hrPts.length ? hrPts[0].at : Infinity,
      batch.bike.length ? batch.bike[0].secMs : Infinity,
    );

    const changedIndices = new Set<number>();
    const machinePatched = new Map<number, NativeBikeBucket>();
    let repairedSamples = 0;
    let firstMachinePatchedIdx = -1;

    for (let i = 0; i < this.samples.length; i++) {
      const tEpochMs = this.sampleTimes[i];
      if (!tEpochMs || tEpochMs < earliestNativeMs - 3000) continue;
      const s = this.samples[i];
      let touched = false;

      if ((s.hr <= 0 || this.backfilled.has(i)) && hrPts.length > 0) {
        const nhr = findNearestHr(tEpochMs);
        if (nhr > 0 && nhr !== s.hr) {
          s.hr = nhr;
          touched = true;
        }
      }

      if (this.meta.equipment !== 'strength' && !this.gpsSource && !this.manualPaceSource && !this.meta.outdoor && bikeBySec.size > 0) {
        const b = findBikeBucket(tEpochMs);
        if (b && b.dev === this.meta.equipment) {
          const fgDropped = this.meta.equipment === 'treadmill'
            ? ((s.spd ?? 0) <= 0.05 && b.spd > 0.2)
            : (s.w <= 0 && s.cad <= 0 && (b.w > 0 || b.cad > 0));
          if (this.backfilled.has(i) || fgDropped) {
            if (this.meta.equipment === 'treadmill') {
              const spd = Math.round(b.spd * 100) / 100;
              const inc = Math.round(b.inc * 10) / 10;
              const cad = Math.round(b.cad);
              s.spd = spd;
              s.inc = inc;
              s.cad = cad;
            } else {
              s.w = Math.round(b.w * 10) / 10;
              s.cad = Math.round(b.cad * 10) / 10;
            }
            machinePatched.set(i, b);
            this.backfilled.delete(i);
            if (firstMachinePatchedIdx < 0) firstMachinePatchedIdx = i;
            touched = true;
          }
        }
      }

      if (touched) {
        changedIndices.add(i);
        repairedSamples++;
      }
    }

    if (firstMachinePatchedIdx >= 0 && this.meta.equipment !== 'strength') {
      let curDist = firstMachinePatchedIdx > 0 ? this.samples[firstMachinePatchedIdx - 1].dist : 0;
      let curKcal = firstMachinePatchedIdx > 0 ? this.samples[firstMachinePatchedIdx - 1].kcal : 0;
      let origPrevDist = firstMachinePatchedIdx > 0 ? this.samples[firstMachinePatchedIdx - 1].dist : 0;
      let origPrevKcal = firstMachinePatchedIdx > 0 ? this.samples[firstMachinePatchedIdx - 1].kcal : 0;
      let prevAirBikeB: NativeBikeBucket | null = firstMachinePatchedIdx > 0 && this.sampleTimes[firstMachinePatchedIdx - 1] > 0
        ? findBikeBucket(this.sampleTimes[firstMachinePatchedIdx - 1]) ?? null
        : null;

      for (let i = firstMachinePatchedIdx; i < this.samples.length; i++) {
        const s = this.samples[i];
        const origDist = s.dist;
        const origKcal = s.kcal;
        const b = machinePatched.get(i);
        let dDist = 0;
        let dKcal = 0;

        if (b) {
          if (this.meta.equipment === 'spin') {
            const pedaling = s.cad > 2 && s.w > 0;
            dDist = pedaling ? Math.cbrt(s.w / 0.23) : 0;
            dKcal = pedaling ? s.w / 1000 : 0;
          } else if (this.meta.equipment === 'treadmill') {
            const spdKmh = s.spd ?? 0;
            if (spdKmh > 0.2) {
              const vMps = spdKmh / 3.6;
              const wt = weightKg > 30 ? weightKg : 88.5;
              dDist = vMps;
              if (packKg > 0) {
                dKcal = pandolfKcalPerMin({ bodyKg: wt, packKg, spdKmh, inclinePct: s.inc ?? 0 }) / 60;
              } else {
                const grade = Math.max(0, s.inc ?? 0) / 100;
                const vMpm = vMps * 60;
                const vo2 = vMps < 2.0
                  ? 3.5 + 0.1 * vMpm + 1.8 * vMpm * grade
                  : 3.5 + 0.2 * vMpm + 0.9 * vMpm * grade;
                dKcal = (vo2 * wt) / 200 / 60;
              }
            }
          } else {
            if (prevAirBikeB && b.dist >= prevAirBikeB.dist) {
              dDist = b.dist - prevAirBikeB.dist;
              dKcal = Math.max(0, b.kcal - prevAirBikeB.kcal);
            } else {
              dDist = b.spd > 0 ? b.spd / 3.6 : 0;
              dKcal = s.w > 0 ? s.w / 1000 : 0;
            }
          }
          prevAirBikeB = b;
        } else {
          dDist = Math.max(0, origDist - origPrevDist);
          dKcal = Math.max(0, origKcal - origPrevKcal);
          prevAirBikeB = null;
        }

        origPrevDist = origDist;
        origPrevKcal = origKcal;
        curDist += dDist;
        curKcal += dKcal;
        if (s.dist !== curDist || s.kcal !== curKcal) {
          s.dist = curDist;
          s.kcal = curKcal;
          changedIndices.add(i);
        }
      }
    }

    if (changedIndices.size > 0) {
      this.recomputeFromSamples();
      if (this.persist) {
        const toSave: Sample[] = [];
        for (const idx of changedIndices) {
          const samp = this.samples[idx];
          if (samp) toSave.push(samp);
        }
        if (toSave.length) this.trackWrite(putSamples(this.meta.id, toSave));
        this.trackWrite(putMeta(this.meta, false));
      }
    }
    return repairedSamples;
  }

  /** Freeze final stats into the meta record (synchronous; call `finalizeAsync()` or `await flush()` before syncing). */
  finalize(): WorkoutMeta {
    this.meta.status = 'finished';
    this.meta.seconds = this.samples.length;
    this.meta.kj = this.kjAcc;
    this.meta.avgW = this.avgW;
    this.meta.avgHr = this.avgHr;
    if (this.samples.some((x) => x.lat !== undefined)) {
      this.meta.distanceM = Math.round(this.samples[this.samples.length - 1].dist * 10) / 10;
    } else if (this.meta.equipment === 'treadmill' && this.lastDist > 0) {
      this.meta.distanceM = Math.round(this.lastDist * 10) / 10;
    }
    Recorder.sessionTimes.delete(this.meta.id);
    if (this.persist) {
      this.trackWrite(putMeta(this.meta));
      finishPolarSession(this.meta, this.samples);
    }
    return this.meta;
  }

  /** Freeze final stats and await all queued IDB sample & metadata writes before returning. */
  async finalizeAsync(): Promise<WorkoutMeta> {
    const meta = this.finalize();
    await this.flush();
    return meta;
  }
}
