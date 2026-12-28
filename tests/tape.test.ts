import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it, vi } from 'vitest';

vi.mock('../src/lifts/store', () => ({
  lifts: {
    videos: new Map(),
    sessions: new Map(),
    routines: new Map(),
    row: () => undefined,
    bestE1rm: () => null,
    previous: () => null,
    changed: { on: () => () => {} },
    saveVideoMeta: vi.fn(),
    addVideo: vi.fn(),
    deleteVideo: vi.fn(),
    saveSession: vi.fn(),
    exOrStub: (id: string) => ({ id, name: id, equip: 'smith', type: 'weight', primary: [], secondary: [] }),
  },
}));

vi.mock('../src/wallboard/sync', () => ({
  wallboard: { pushNow: vi.fn() },
}));

import {
  formatPreviewAge,
  GYM_CAM_PREVIEW_DRIVE_FALLBACK,
  gymCam,
  gymCamConfigLinkState,
} from '../src/lifts/gymCam';
import { lifts } from '../src/lifts/store';
import { castClipToWallboard, closeWallboardReplay, switchWallboardReplayView } from '../src/ui/lifts/video';
import { getWallboardReplay } from '../src/wallboard/state';
import { getSettings, updateSettings } from '../src/store/settings';
import {
  applyClipMarker,
  buildCoachAngleOptions,
  buildTimelineCandidates,
  formatCandidateLabel,
  burstScrubPosition,
  computeClipZoomWindow,
  computeScrubWindow,
  computeSetBracketContext,
  computeSetSearchContext,
  dragScrubTrimHandle,
  findNearestFrameIndex,
  fmtRelativeToCheck,
  formatCamListSummary,
  isTapeWithinRetention,
  nextBurstPlayIndex,
  nextRecordedView,
  orderedRecordedViews,
  orderSheetCameras,
  pickCandidateForSet,
  pickNearestBurstIndex,
  resolveClipSoundState,
  resolveShareExportAudioState,
  resolveStagePlaySource,
  shortCamLabel,
  shortExerciseName,
  tapeDaysRemaining,
} from '../src/lifts/tape';

describe('tape linking & scrubbing helpers', () => {
  it('picks the most recent burst ending before or near checkedMs (ignoring buddy sets later)', () => {
    const bursts = [
      { startMs: 100_000, endMs: 140_000 },
      { startMs: 220_000, endMs: 260_000 },
      { startMs: 310_000, endMs: 350_000 }, // buddy went after you checked off at 268_000
    ];
    expect(pickNearestBurstIndex([], 268_000)).toBe(-1);
    expect(pickNearestBurstIndex(bursts, 268_000)).toBe(1);
    expect(pickNearestBurstIndex(bursts, 263_000)).toBe(1); // slightly inside +5s tolerance
    expect(pickNearestBurstIndex(bursts, 142_000)).toBe(0);
    // Checked earlier than any recorded burst -> falls back to closest overall (index 0)
    expect(pickNearestBurstIndex(bursts, 80_000)).toBe(0);
  });

  it('computes 5m / 15m / All scrub windows clamped inside tape bounds', () => {
    const minMs = 1_000_000;
    const maxMs = minMs + 30 * 60_000; // 30m session

    expect(computeScrubWindow(minMs, maxMs, minMs + 10 * 60_000, null)).toEqual({
      winStart: minMs,
      winEnd: maxMs,
    });

    const w5 = computeScrubWindow(minMs, maxMs, minMs + 12 * 60_000, 5);
    expect(w5.winEnd - w5.winStart).toBe(5 * 60_000);
    expect(w5.winStart).toBe(minMs + 9.5 * 60_000);

    // Clamped near start
    const wStart = computeScrubWindow(minMs, maxMs, minMs + 30_000, 5);
    expect(wStart.winStart).toBe(minMs);
    expect(wStart.winEnd).toBe(minMs + 5 * 60_000);

    // Clamped near end
    const wEnd = computeScrubWindow(minMs, maxMs, maxMs - 20_000, 15);
    expect(wEnd.winEnd).toBe(maxMs);
    expect(wEnd.winStart).toBe(maxMs - 15 * 60_000);
  });

  it('updates IN/OUT clip markers cleanly while keeping [3s .. 120s] valid windows', () => {
    const minMs = 100_000;
    const maxMs = 400_000;

    // Moving IN past existing OUT auto-adjusts OUT to +45s
    expect(applyClipMarker(110_000, 140_000, 200_000, 'in', minMs, maxMs)).toEqual({
      inMs: 200_000,
      outMs: 245_000,
    });

    // Moving IN way too far back (>120s span) tightens OUT to +45s
    expect(applyClipMarker(250_000, 300_000, 120_000, 'in', minMs, maxMs)).toEqual({
      inMs: 120_000,
      outMs: 165_000,
    });

    // Setting OUT normally keeps existing valid IN
    expect(applyClipMarker(200_000, 245_000, 232_000, 'out', minMs, maxMs)).toEqual({
      inMs: 200_000,
      outMs: 232_000,
    });

    // Setting OUT before IN pulls IN back by 45s
    expect(applyClipMarker(250_000, 290_000, 180_000, 'out', minMs, maxMs)).toEqual({
      inMs: 135_000,
      outMs: 180_000,
    });
  });

  it('formats short camera names and check-off offsets', () => {
    expect(shortCamLabel('Rack Cam')).toBe('Rack');
    expect(shortCamLabel('Smith Cam')).toBe('Smith');
    expect(formatCamListSummary(['Rack Cam'])).toBe('Rack');
    expect(formatCamListSummary(['Smith Wide', 'Smith Cam'])).toBe('★ Smith Wide + Smith');
    expect(
      orderSheetCameras(['Fly Machine Cam'], ['Rack Cam', 'Smith Cam', 'Fly Machine Cam', 'Smith Wide']),
    ).toEqual(['Fly Machine Cam', 'Rack Cam', 'Smith Cam', 'Smith Wide']);
    expect(
      orderSheetCameras(['Smith Wide', 'Smith Cam'], ['Rack Cam', 'Smith Cam', 'Smith Wide']),
    ).toEqual(['Smith Wide', 'Smith Cam', 'Rack Cam']);
    expect(fmtRelativeToCheck(100_000, 102_000)).toBe('right at ✓');
    expect(fmtRelativeToCheck(100_000, 145_000)).toBe('45s before ✓');
    expect(fmtRelativeToCheck(100_000, 200_000)).toBe('1m 40s before ✓');
    expect(fmtRelativeToCheck(180_000, 120_000)).toBe('1m after ✓');
  });

  it('binary-searches local tape frames for synchronous 60 fps scrubbing', () => {
    expect(findNearestFrameIndex([], 1000)).toBe(-1);
    expect(findNearestFrameIndex([{ tsMs: 5000 }], 9999)).toBe(0);

    const frames = [
      { tsMs: 100_000 },
      { tsMs: 102_000 },
      { tsMs: 104_000 },
      { tsMs: 108_000 },
    ];
    expect(findNearestFrameIndex(frames, 90_000)).toBe(0);
    expect(findNearestFrameIndex(frames, 120_000)).toBe(3);
    expect(findNearestFrameIndex(frames, 104_000)).toBe(2);
    expect(findNearestFrameIndex(frames, 102_900)).toBe(1);
    expect(findNearestFrameIndex(frames, 103_000)).toBe(1); // midpoint ties to lower index
    expect(findNearestFrameIndex(frames, 103_200)).toBe(2);
    expect(findNearestFrameIndex(frames, 106_500)).toBe(3);
  });

  it('expands Scrub Tape timeline around IN/OUT clip markers across the full rail width', () => {
    const minMs = 1_000_000;
    const maxMs = minMs + 20 * 60_000; // 20m workout tape
    const inMs = minMs + 8 * 60_000;
    const outMs = inMs + 40_000; // 40s set (~3% of 20m)

    const wIn = computeClipZoomWindow(minMs, maxMs, inMs, outMs, 'in_set');
    expect(wIn.winStart).toBe(inMs - 8_000);
    expect(wIn.winEnd - wIn.winStart).toBeGreaterThanOrEqual(75_000);
    expect(wIn.winEnd - wIn.winStart).toBeLessThanOrEqual(110_000);

    const wBoth = computeClipZoomWindow(minMs, maxMs, inMs, outMs, 'both_set');
    // 40s * 0.14 = 5.6s pad on each side -> ~51.2s total window (~78% bar fill!)
    expect(wBoth.winStart).toBe(inMs - 5600);
    expect(wBoth.winEnd).toBe(outMs + 5600);
    expect(wBoth.winEnd - wBoth.winStart).toBe(51_200);

    // Clamps safely to tape edges
    const wEdge = computeClipZoomWindow(minMs, maxMs, minMs + 1000, minMs + 25_000, 'both_set');
    expect(wEdge.winStart).toBe(minMs);
    expect(wEdge.winEnd).toBe(minMs + 25_000 + 4000);
  });

  it('computes normalized burst scrub progress and playback frame stepping', () => {
    expect(burstScrubPosition(100_000, 140_000, 100_000)).toEqual({ pct: 0, elapsedSec: 0, totalSec: 40 });
    expect(burstScrubPosition(100_000, 140_000, 120_000)).toEqual({ pct: 50, elapsedSec: 20, totalSec: 40 });
    expect(burstScrubPosition(100_000, 140_000, 140_000)).toEqual({ pct: 100, elapsedSec: 40, totalSec: 40 });
    expect(burstScrubPosition(100_000, 140_000, 90_000)).toEqual({ pct: 0, elapsedSec: 0, totalSec: 40 });
    expect(burstScrubPosition(100_000, 140_000, 180_000)).toEqual({ pct: 100, elapsedSec: 40, totalSec: 40 });

    const frames = [{ tsMs: 100_000 }, { tsMs: 102_000 }, { tsMs: 104_000 }];
    expect(nextBurstPlayIndex([], 100_000)).toBe(-1);
    expect(nextBurstPlayIndex([{ tsMs: 100_000 }], 100_000)).toBe(0);
    expect(nextBurstPlayIndex(frames, 100_000)).toBe(1);
    expect(nextBurstPlayIndex(frames, 101_900)).toBe(2);
    expect(nextBurstPlayIndex(frames, 104_000)).toBe(0);
  });

  it('tracks tape retention boundary and days remaining accurately', () => {
    const day = 86_400_000;
    const t0 = 1_763_500_000_000;
    expect(isTapeWithinRetention(null, 14, t0)).toBe(false);
    expect(isTapeWithinRetention(0, 14, t0)).toBe(false);
    expect(tapeDaysRemaining(null, 14, t0)).toBe(0);

    // Fresh clip & day 13.9
    expect(isTapeWithinRetention(t0, 14, t0 + 1000)).toBe(true);
    expect(tapeDaysRemaining(t0, 14, t0 + 1000)).toBe(14);
    expect(isTapeWithinRetention(t0, 14, t0 + 13.9 * day)).toBe(true);
    expect(tapeDaysRemaining(t0, 14, t0 + 13.9 * day)).toBe(1);

    // Exact 14-day boundary and day 15 -> expired
    expect(isTapeWithinRetention(t0, 14, t0 + 14 * day)).toBe(false);
    expect(tapeDaysRemaining(t0, 14, t0 + 14 * day)).toBe(0);
    expect(isTapeWithinRetention(t0, 14, t0 + 15 * day)).toBe(false);
    expect(tapeDaysRemaining(t0, 14, t0 + 15 * day)).toBe(0);

    // Custom retention (7d vs 21d)
    expect(isTapeWithinRetention(t0, 7, t0 + 8 * day)).toBe(false);
    expect(isTapeWithinRetention(t0, 21, t0 + 18 * day)).toBe(true);
    expect(tapeDaysRemaining(t0, 21, t0 + 18 * day)).toBe(3);
  });

  it('builds deduplicated spatial-ordered coach angle options and expires un-saved tape angles cleanly', () => {
    // 2-cam + 3-cam within retention follows configuredCameras order
    expect(
      buildCoachAngleOptions({
        primaryCamera: 'Smith Cam',
        tapeCameras: ['Rack Cam', 'Smith Cam', 'Low Knee Cam'],
        configuredCameras: ['Rack Cam', 'Smith Cam', 'Low Knee Cam'],
      }),
    ).toEqual([
      { camera: 'Rack Cam', label: 'Rack', kind: 'tape' },
      { camera: 'Smith Cam', label: 'Smith', kind: 'primary' },
      { camera: 'Low Knee Cam', label: 'Low Knee', kind: 'tape' },
    ]);

    // Post-14d expiry with no saved sibling leaves only primary (caller hides switcher when length <= 1)
    expect(
      buildCoachAngleOptions({
        primaryCamera: 'Rack Cam',
        tapeCameras: [],
        configuredCameras: ['Rack Cam', 'Smith Cam'],
      }),
    ).toEqual([{ camera: 'Rack Cam', label: 'Rack', kind: 'primary' }]);

    // Post-14d expiry WITH saved sibling retains permanent sibling angle
    expect(
      buildCoachAngleOptions({
        primaryCamera: 'Rack Cam',
        savedSiblingCameras: ['Smith Cam'],
        tapeCameras: [],
        configuredCameras: ['Rack Cam', 'Smith Cam'],
      }),
    ).toEqual([
      { camera: 'Rack Cam', label: 'Rack', kind: 'primary' },
      { camera: 'Smith Cam', label: 'Smith', kind: 'saved' },
    ]);

    // Deduplication: saved sibling that also has live tape keeps kind='saved'
    expect(
      buildCoachAngleOptions({
        primaryCamera: 'Rack Cam',
        savedSiblingCameras: ['Smith Cam', 'Smith Cam'],
        tapeCameras: ['Rack Cam', 'Smith Cam', 'Low Knee Cam'],
        configuredCameras: ['Rack Cam', 'Smith Cam', 'Low Knee Cam'],
      }),
    ).toEqual([
      { camera: 'Rack Cam', label: 'Rack', kind: 'primary' },
      { camera: 'Smith Cam', label: 'Smith', kind: 'saved' },
      { camera: 'Low Knee Cam', label: 'Low Knee', kind: 'tape' },
    ]);
  });

  it('resolves Gym Cam Config vs offline Drive Preview link states and caches /api/ping preview metadata', async () => {
    const now = 1_795_200_000_000;
    expect(formatPreviewAge(null, now)).toBe('Current camera views on Google Drive');
    expect(formatPreviewAge(now - 30_000, now)).toBe('Updated just now');
    expect(formatPreviewAge(now - 18 * 60_000, now)).toBe('Updated 18m ago');
    expect(formatPreviewAge(now - 4 * 3_600_000, now)).toBe('Updated 4h ago');

    const localState = gymCamConfigLinkState({
      online: true,
      probing: false,
      enabled: true,
      baseUrl: 'http://192.168.1.152:8766/',
      previewUrl: 'https://drive.google.com/file/d/abc123/view',
      previewUpdatedMs: now - 300_000,
      nowMs: now,
    });
    expect(localState).toEqual({
      mode: 'local',
      href: 'http://192.168.1.152:8766',
      btnLabel: 'Config ↗',
      btnPrimary: true,
      showOfflineBanner: false,
      previewHref: 'https://drive.google.com/file/d/abc123/view',
      bannerSub: '',
    });

    const probingOffline = gymCamConfigLinkState({
      online: false,
      probing: true,
      enabled: true,
      baseUrl: 'http://192.168.1.152:8766',
      previewUrl: '',
      previewUpdatedMs: null,
      nowMs: now,
    });
    expect(probingOffline.mode).toBe('offline');
    expect(probingOffline.btnLabel).toBe('Preview ↗');
    expect(probingOffline.btnPrimary).toBe(false);
    expect(probingOffline.showOfflineBanner).toBe(false);
    expect(probingOffline.href).toBe(GYM_CAM_PREVIEW_DRIVE_FALLBACK);

    const awayState = gymCamConfigLinkState({
      online: false,
      probing: false,
      enabled: true,
      baseUrl: 'http://192.168.1.152:8766',
      previewUrl: 'https://drive.google.com/file/d/abc123/view',
      previewUpdatedMs: now - 12 * 60_000,
      nowMs: now,
    });
    expect(awayState).toEqual({
      mode: 'offline',
      href: 'https://drive.google.com/file/d/abc123/view',
      btnLabel: 'Preview ↗',
      btnPrimary: false,
      showOfflineBanner: true,
      previewHref: 'https://drive.google.com/file/d/abc123/view',
      bannerSub: 'Updated 12m ago · Google Drive',
    });

    const origFetch = globalThis.fetch;
    const origSettings = getSettings();
    try {
      updateSettings({
        gymCamEnabled: true,
        gymCamUrl: 'http://192.168.1.152:8766',
        gymCamPreviewUrl: '',
        gymCamPreviewUpdatedMs: null,
      });
      globalThis.fetch = vi.fn(async () =>
        new Response(
          JSON.stringify({
            service: 'armory-cam',
            serverEpochMs: now,
            recording: false,
            paused: false,
            retentionDays: 14,
            cameras: ['Rack Cam', 'Smith Cam'],
            previewDriveUrl: 'https://drive.google.com/file/d/testfid9876543210abcdef/view',
            previewUpdatedMs: now - 60_000,
          }),
          { status: 200 },
        ),
      ) as unknown as typeof fetch;

      const onRes = await gymCam.probe(500, true);
      expect(onRes.online).toBe(true);
      expect(gymCam.online).toBe(true);
      expect(getSettings().gymCamPreviewUrl).toBe('https://drive.google.com/file/d/testfid9876543210abcdef/view');
      expect(getSettings().gymCamPreviewUpdatedMs).toBe(now - 60_000);

      // Strict probe transitions online -> offline on the first failed check
      globalThis.fetch = vi.fn(async () => {
        throw new Error('LAN unreachable');
      }) as unknown as typeof fetch;
      const offRes = await gymCam.probe(500, true);
      expect(offRes.online).toBe(false);
      expect(gymCam.online).toBe(false);
    } finally {
      globalThis.fetch = origFetch;
      updateSettings({
        gymCamEnabled: origSettings.gymCamEnabled,
        gymCamUrl: origSettings.gymCamUrl,
        gymCamPreviewUrl: origSettings.gymCamPreviewUrl,
        gymCamPreviewUpdatedMs: origSettings.gymCamPreviewUpdatedMs,
      });
    }
  });

  it('defaults Gym-Cam clip saves to room audio (includeAudio=true) and supports opt-out silent + stripping', async () => {
    const origFetch = globalThis.fetch;
    const origSettings = getSettings();
    const calls: { url: string; body?: Record<string, unknown> }[] = [];
    try {
      updateSettings({ gymCamEnabled: true, gymCamUrl: 'http://192.168.1.152:8766' });
      gymCam.online = true;

      globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const body = init?.body ? JSON.parse(String(init.body)) : undefined;
        calls.push({ url, body });
        if (url.includes('/api/tape/angles')) {
          return new Response(
            JSON.stringify({ ok: true, retentionDays: 14, cameras: ['Rack Cam', 'Smith Cam'], audioAvailable: true }),
            { status: 200 },
          );
        }
        if (url.includes('/api/clip/audio')) {
          return new Response(
            JSON.stringify({
              ok: true,
              lanUrl: '/clips/2026-11-21/bench_01.mp4',
              fileName: 'bench_01.mp4',
              bytes: body?.includeAudio ? 450_000 : 380_000,
              hasAudio: !!body?.includeAudio,
              audioSource: body?.includeAudio ? 'powerconf' : 'none',
            }),
            { status: 200 },
          );
        }
        return new Response(
          JSON.stringify({
            ok: true,
            lanUrl: '/clips/2026-11-21/bench_01.mp4',
            fileName: 'bench_01.mp4',
            camera: 'Rack Cam',
            durationSec: 12,
            startMs: 1_000_000,
            endMs: 1_012_000,
            bytes: body?.includeAudio ? 450_000 : 380_000,
            hasAudio: !!body?.includeAudio,
          }),
          { status: 200 },
        );
      }) as unknown as typeof fetch;

      const target = {
        session: { id: 's1', name: 'Upper', routineId: null, eventId: null, startMs: 990_000, endMs: null, status: 'active' as const, exs: [], rpe: null, bwKg: null },
        se: { uid: 'se1', exId: 'bench', sets: [] },
        set: { id: 'st1', w: 100, r: 5, done: true, kind: 'n' as const, vids: [] },
      };

      const soundMeta = await gymCam.saveWindowClip(target, 'Rack Cam', 1_000_000, 1_012_000);
      expect(calls[calls.length - 1].body?.includeAudio).toBe(true);
      expect(soundMeta?.hasAudio).toBe(true);

      const silentMeta = await gymCam.saveWindowClip(target, 'Rack Cam', 1_000_000, 1_012_000, { includeAudio: false });
      expect(calls[calls.length - 1].body?.includeAudio).toBe(false);
      expect(silentMeta?.hasAudio).toBe(false);

      const mediaInfo = await gymCam.getTapeMediaInfo('s1', 1_000_000, 1_012_000);
      expect(mediaInfo).toEqual({ cameras: ['Rack Cam', 'Smith Cam'], audioAvailable: true });
      expect(gymCam.roomAudioUrl(1_000_000, 1_012_000)).toBe(
        'http://192.168.1.152:8766/api/audio/clip?startMs=1000000&endMs=1012000',
      );

      const stripped = await gymCam.setClipAudio(soundMeta!, false);
      expect(stripped?.hasAudio).toBe(false);
      expect(stripped?.bytes).toBe(380_000);
    } finally {
      gymCam.online = false;
      globalThis.fetch = origFetch;
      updateSettings({ gymCamEnabled: origSettings.gymCamEnabled, gymCamUrl: origSettings.gymCamUrl });
    }
  });

  it('reconciles backfilled hasAudio, bytes, and Drive URL via syncDriveLinks', async () => {
    const origFetch = globalThis.fetch;
    const origSettings = getSettings();
    const vids = lifts.videos;
    const saveSpy = vi.mocked(lifts.saveVideoMeta);
    vids.clear();
    saveSpy.mockClear();
    try {
      updateSettings({ gymCamEnabled: true, gymCamUrl: 'http://192.168.1.152:8766' });
      gymCam.online = true;
      vids.set('v_old', {
        id: 'v_old',
        sessionId: 's1',
        exId: 'leg_machine',
        setId: 'st1',
        ms: 1_000_000,
        mime: 'video/mp4',
        bytes: 4_616_731,
        thumb: '',
        linkOnly: true,
        source: 'gymcam',
        fileName: 'Leg_machine_sit_up_192147_837744.mp4',
        uri: 'https://drive.google.com/file/d/old123/view',
        hasAudio: false,
      });

      globalThis.fetch = vi.fn(async () =>
        new Response(
          JSON.stringify({
            clips: [
              {
                fileName: 'Leg_machine_sit_up_192147_837744.mp4',
                driveUrl: 'https://drive.google.com/file/d/new456/view',
                hasAudio: true,
                bytes: 4_975_000,
              },
            ],
          }),
          { status: 200 },
        ),
      ) as unknown as typeof fetch;

      const count = await gymCam.syncDriveLinks();
      expect(count).toBe(1);
      expect(saveSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          id: 'v_old',
          hasAudio: true,
          bytes: 4_975_000,
          uri: 'https://drive.google.com/file/d/new456/view',
        }),
      );
    } finally {
      vids.clear();
      saveSpy.mockClear();
      gymCam.online = false;
      globalThis.fetch = origFetch;
      updateSettings({ gymCamEnabled: origSettings.gymCamEnabled, gymCamUrl: origSettings.gymCamUrl });
    }
  });

  it('orders and cycles recorded multi-view Gym-Cam clips cleanly and returns null when no other view exists', () => {
    const cRack = { id: 'v_rack', camera: 'Rack Cam', lanUrl: 'http://192.168.1.152:8766/clips/rack.mp4' };
    const cRack2 = { id: 'v_rack2', camera: 'Rack Cam', lanUrl: 'http://192.168.1.152:8766/clips/rack2.mp4' };
    const cSmith = { id: 'v_smith', camera: 'Smith Cam', lanUrl: 'http://192.168.1.152:8766/clips/smith.mp4' };
    const cWide = { id: 'v_wide', camera: 'Smith Wide', lanUrl: 'http://192.168.1.152:8766/clips/wide.mp4' };
    const cPhone = { id: 'v_phone', camera: undefined, lanUrl: undefined };

    // Single view or same-camera duplicate + non-LAN phone clip -> no other views
    expect(orderedRecordedViews([cRack, cPhone], ['Rack Cam'])).toEqual([cRack]);
    expect(nextRecordedView([cRack, cPhone], { id: 'v_rack', camera: 'Rack Cam' }, ['Rack Cam'])).toBeNull();
    expect(orderedRecordedViews([cRack, cRack2], ['Rack Cam'])).toEqual([cRack2]);
    expect(nextRecordedView([cRack, cRack2], { id: 'v_rack2', camera: 'Rack Cam' }, ['Rack Cam'])).toBeNull();

    // Respects preferredCameras order (e.g. Pull-Up: Smith Wide first, then Smith Cam)
    const pullUpViews = orderedRecordedViews([cSmith, cWide], ['Smith Wide', 'Smith Cam']);
    expect(pullUpViews.map((v) => v.id)).toEqual(['v_wide', 'v_smith']);
    expect(nextRecordedView([cSmith, cWide], { id: 'v_wide' }, ['Smith Wide', 'Smith Cam'])).toEqual({
      next: cSmith,
      index: 1,
      total: 2,
    });
    expect(nextRecordedView([cSmith, cWide], { id: 'v_smith' }, ['Smith Wide', 'Smith Cam'])).toEqual({
      next: cWide,
      index: 0,
      total: 2,
    });

    // 3-view cycle wraps around cleanly (Rack -> Smith -> Smith Wide -> Rack)
    const prefs = ['Rack Cam', 'Smith Cam', 'Smith Wide'];
    const three = [cWide, cRack, cSmith];
    expect(nextRecordedView(three, { id: 'v_rack' }, prefs)).toEqual({ next: cSmith, index: 1, total: 3 });
    expect(nextRecordedView(three, { camera: 'Smith Cam' }, prefs)).toEqual({ next: cWide, index: 2, total: 3 });
    expect(nextRecordedView(three, { id: 'v_wide' }, prefs)).toEqual({ next: cRack, index: 0, total: 3 });
  });

  it('switches live Wallboard replay views end-to-end, preserving rate and resetting 2x playback, or reports "No other views"', () => {
    closeWallboardReplay();
    lifts.videos.clear();
    lifts.sessions.clear();
    try {
      // No active replay -> "No video playing"
      expect(switchWallboardReplayView('sess_sw')).toEqual({
        ok: false,
        text: 'No video playing on TV',
        speech: 'No video playing',
      });

      const v1 = {
        id: 'vid_smith',
        sessionId: 'sess_sw',
        exId: 'smith-machine-row',
        setId: 'set_1',
        ms: 1000,
        mime: 'video/mp4',
        bytes: 100_000,
        thumb: '',
        source: 'gymcam' as const,
        camera: 'Smith Cam',
        lanUrl: 'http://192.168.1.152:8766/clips/row_smith.mp4',
        durationSec: 12,
      };
      const v2 = {
        ...v1,
        id: 'vid_wide',
        camera: 'Smith Wide',
        lanUrl: 'http://192.168.1.152:8766/clips/row_wide.mp4',
      };
      lifts.videos.set(v1.id, v1);
      lifts.sessions.set('sess_sw', {
        id: 'sess_sw',
        name: 'Upper 1',
        routineId: null,
        eventId: null,
        startMs: 1000,
        endMs: null,
        status: 'active',
        exs: [{
          uid: 'se_row',
          exId: 'smith-machine-row',
          cams: ['Smith Cam', 'Smith Wide'],
          sets: [{ id: 'set_1', w: 50, r: 10, done: true, kind: 'n', vids: [v1.id] }],
        }],
        rpe: null,
        bwKg: null,
      });

      // Single recorded view -> keeps playing and reports "No other views"
      expect(castClipToWallboard(v1, { rate: 0.5, exName: 'Smith Machine Row', setLabel: 'Set 1' })).toBe(true);
      const before = getWallboardReplay()!;
      expect(before.id).toBe(v1.id);
      expect(switchWallboardReplayView('sess_sw')).toEqual({
        ok: false,
        text: 'No other views',
        speech: 'No other views',
      });
      expect(getWallboardReplay()?.id).toBe(v1.id);

      // Add second recorded view -> switches to Smith Wide, preserves 0.5x rate, sets view 2/2 and fresh 2x playback expiry
      lifts.videos.set(v2.id, v2);
      lifts.sessions.get('sess_sw')!.exs[0].sets[0].vids = [v1.id, v2.id];
      const sw1 = switchWallboardReplayView('sess_sw');
      expect(sw1).toEqual({
        ok: true,
        text: 'TV view → Smith Wide (2/2)',
        speech: 'Switching to Smith Wide',
      });
      const after1 = getWallboardReplay()!;
      expect(after1.id).toBe(v2.id);
      expect(after1.camera).toBe('Smith Wide');
      expect(after1.subtitle).toBe('Set 1 · Smith Wide');
      expect(after1.rate).toBe(0.5);
      expect(after1.viewIndex).toBe(2);
      expect(after1.viewCount).toBe(2);
      expect(after1.expiresAtMs).toBeGreaterThan(after1.startedAtMs);

      // Switching again cycles back to Smith Cam (1/2)
      const sw2 = switchWallboardReplayView('sess_sw');
      expect(sw2).toEqual({
        ok: true,
        text: 'TV view → Smith (1/2)',
        speech: 'Switching to Smith',
      });
      expect(getWallboardReplay()?.id).toBe(v1.id);
      expect(getWallboardReplay()?.viewIndex).toBe(1);
    } finally {
      closeWallboardReplay();
      lifts.videos.clear();
      lifts.sessions.clear();
    }
  });

  it('uses strict trigger-to-trigger endMs without +2s padding and sends stable requestId for armed & guest manual recordings', async () => {
    const origFetch = globalThis.fetch;
    const origSettings = getSettings();
    const calls: { url: string; body?: Record<string, unknown> }[] = [];
    const dateSpy = vi.spyOn(Date, 'now');
    try {
      updateSettings({ gymCamEnabled: true, gymCamUrl: 'http://192.168.1.152:8766' });
      gymCam.online = true;
      gymCam.clockOffsetMs = 0;

      globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const body = init?.body ? JSON.parse(String(init.body)) : undefined;
        calls.push({ url, body });
        return new Response(
          JSON.stringify({
            ok: true,
            lanUrl: '/clips/2026-11-26/bench_manual.mp4',
            fileName: 'bench_manual.mp4',
            camera: 'Rack Cam',
            durationSec: 20,
            startMs: body?.startMs,
            endMs: body?.endMs,
            bytes: 400_000,
          }),
          { status: 200 },
        );
      }) as unknown as typeof fetch;

      const sess = {
        id: 's_manual',
        name: 'Upper 1',
        routineId: null,
        eventId: null,
        startMs: 1_000_000,
        endMs: null,
        status: 'active' as const,
        exs: [],
        rpe: null,
        bwKg: null,
      };
      const se = { uid: 'se_bp', exId: 'barbell-bench-press', sets: [] };
      const set = { id: 'st_bp1', w: 100, r: 5, done: false, kind: 'n' as const, vids: [] };

      dateSpy.mockReturnValue(1_020_000);
      gymCam.armSet(sess, se, set, ['Rack Cam'], 1_000_000);
      const armedRes = await gymCam.stopAndSaveArmed(sess, se, set);
      expect(armedRes).toHaveLength(1);
      const armedBody = calls[0].body!;
      expect(armedBody.startMs).toBe(1_000_000);
      expect(armedBody.endMs).toBe(1_020_000);
      expect(armedBody.requestId).toBe('set_st_bp1_1000000_1020000');

      dateSpy.mockReturnValue(1_050_000);
      gymCam.armGuest(sess, 'Smith Cam');
      dateSpy.mockReturnValue(1_068_500);
      const guestRes = await gymCam.stopAndSaveGuest(sess);
      expect(guestRes).not.toBeNull();
      const guestBody = calls[1].body!;
      expect(guestBody.startMs).toBe(1_050_000);
      expect(guestBody.endMs).toBe(1_068_500);
      expect(guestBody.requestId).toBe('guest_1050000_1068500_Smith Cam');
    } finally {
      dateSpy.mockRestore();
      gymCam.cancelArm();
      gymCam.cancelGuest();
      gymCam.online = false;
      globalThis.fetch = origFetch;
      updateSettings({ gymCamEnabled: origSettings.gymCamEnabled, gymCamUrl: origSettings.gymCamUrl });
      lifts.videos.clear();
      lifts.sessions.clear();
    }
  });

  it('computes batch-aware set search contexts and maps 3x10 sets chronologically while skipping claimed clips', () => {
    const tStart = 1_700_000_000_000;
    const prevEndAt = tStart + 300_000; // 5m in
    const batchAt = tStart + 720_000;   // 12m in (user did 3 sets and tapped ✓✓ or check-check-check)
    const videos = new Map<string, { clipStartMs?: number; clipEndMs?: number; durationSec?: number }>([
      ['v_prev', { clipStartMs: prevEndAt - 35_000, clipEndMs: prevEndAt, durationSec: 35 }],
    ]);

    const sess = {
      startMs: tStart,
      endMs: null,
      exs: [
        {
          sets: [
            { id: 'ex1_s1', done: true, at: prevEndAt, vids: ['v_prev'] },
          ],
        },
        {
          sets: [
            { id: 'lp_1', done: true, at: batchAt },
            { id: 'lp_2', done: true, at: batchAt + 4_000 },
            { id: 'lp_3', done: true, at: batchAt + 9_000 },
          ],
        },
      ],
    };

    // Candidates detected across the session: ex1 (claimed) + 3 lat pulldown sets inside batch window
    const candidates = [
      { startMs: prevEndAt - 35_000, endMs: prevEndAt },
      { startMs: prevEndAt + 60_000, endMs: prevEndAt + 95_000 },
      { startMs: prevEndAt + 180_000, endMs: prevEndAt + 215_000 },
      { startMs: prevEndAt + 300_000, endMs: prevEndAt + 338_000 },
    ];

    const ctx1 = computeSetSearchContext(sess, sess.exs[1], 0, 0, videos);
    const ctx2 = computeSetSearchContext(sess, sess.exs[1], 1, 0, videos);
    const ctx3 = computeSetSearchContext(sess, sess.exs[1], 2, 0, videos);

    expect(ctx1.batchSize).toBe(3);
    expect(ctx1.windowStartMs).toBe(prevEndAt);
    expect(ctx1.claimedRanges).toHaveLength(1);

    const m1 = pickCandidateForSet(candidates, ctx1);
    const m2 = pickCandidateForSet(candidates, ctx2);
    const m3 = pickCandidateForSet(candidates, ctx3);

    expect(m1.claimedFlags).toEqual([true, false, false, false]);
    expect(m1.selectedIdx).toBe(1);
    expect(m2.selectedIdx).toBe(2);
    expect(m3.selectedIdx).toBe(3);
    expect(m1.batchMatches.map((m) => m.setId)).toEqual(['lp_1', 'lp_2', 'lp_3']);
    expect(m1.batchMatches.map((m) => m.candidate.startMs)).toEqual([
      candidates[1].startMs,
      candidates[2].startMs,
      candidates[3].startMs,
    ]);
  });

  it('auto-skips accidental gymCam arm recordings shorter than 3 seconds and clears server arm', async () => {
    const origFetch = globalThis.fetch;
    const origSettings = { ...getSettings() };
    const dateSpy = vi.spyOn(Date, 'now');
    const calls: string[] = [];
    try {
      updateSettings({ gymCamEnabled: true, gymCamUrl: 'http://192.168.1.152:8766' });
      gymCam.online = true;
      gymCam.clockOffsetMs = 0;
      globalThis.fetch = vi.fn(async (url: RequestInfo | URL) => {
        calls.push(String(url));
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }) as unknown as typeof fetch;

      const sess = {
        id: 's_short',
        name: 'Upper',
        routineId: null,
        eventId: null,
        startMs: 1_000_000,
        endMs: null,
        status: 'active' as const,
        exs: [],
        rpe: null,
        bwKg: null,
      };
      const se = { uid: 'se_s', exId: 'barbell-bench-press', sets: [] };
      const set = { id: 'st_s1', w: 100, r: 5, done: false, kind: 'n' as const, vids: [] };

      dateSpy.mockReturnValue(1_002_200); // only 2.2s after arm start 1_000_000
      gymCam.armSet(sess, se, set, ['Rack Cam'], 1_000_000);
      const res = await gymCam.stopAndSaveArmed(sess, se, set);
      expect(res).toEqual([]);
      expect(gymCam.lastSkippedShort).toBe(true);
      expect(gymCam.isArmed(set.id)).toBe(false);
      expect(calls.some((u) => u.endsWith('/api/clip/cancel'))).toBe(true);
      expect(calls.some((u) => u.endsWith('/api/clip'))).toBe(false);
    } finally {
      dateSpy.mockRestore();
      gymCam.cancelArm();
      gymCam.online = false;
      globalThis.fetch = origFetch;
      updateSettings({ gymCamEnabled: origSettings.gymCamEnabled, gymCamUrl: origSettings.gymCamUrl });
    }
  });

  it('resolves Coach View sound states across baked, live 14d preview, checking, and unavailable modes', () => {
    // 1. Baked audio is always enabled with no expiry warning
    expect(
      resolveClipSoundState({
        hasBaked: true,
        legacyMaybe: false,
        tapeAvail: false,
        tapeAudioAvail: false,
        tapeChecked: true,
        gymCamOnline: false,
        withinRetention: false,
        daysLeft: 0,
        viewIsPreview: false,
        soundPreviewOn: true,
      }),
    ).toEqual({
      mode: 'baked',
      disabled: false,
      label: '🔊 Sound',
      unavailableReason: '',
      showExpiryBanner: false,
      canBake: false,
    });

    // 2. Live 14-day preview on a silent saved clip shows expiry warning + bake button when Sound is checked
    expect(
      resolveClipSoundState({
        hasBaked: false,
        legacyMaybe: false,
        tapeAvail: true,
        tapeAudioAvail: true,
        tapeChecked: true,
        gymCamOnline: true,
        withinRetention: true,
        daysLeft: 11,
        viewIsPreview: false,
        soundPreviewOn: true,
      }),
    ).toEqual({
      mode: 'preview',
      disabled: false,
      label: '🔊 Sound',
      unavailableReason: '',
      showExpiryBanner: true,
      canBake: true,
    });

    // 3. Live 14-day preview on a temp angle preview shows warning without bake button
    expect(
      resolveClipSoundState({
        hasBaked: false,
        legacyMaybe: false,
        tapeAvail: true,
        tapeAudioAvail: true,
        tapeChecked: true,
        gymCamOnline: true,
        withinRetention: true,
        daysLeft: 11,
        viewIsPreview: true,
        soundPreviewOn: true,
      }),
    ).toMatchObject({
      mode: 'preview',
      disabled: false,
      showExpiryBanner: true,
      canBake: false,
    });

    // 4. Checking OptiPlex audio availability disables checkbox temporarily
    expect(
      resolveClipSoundState({
        hasBaked: false,
        legacyMaybe: false,
        tapeAvail: true,
        tapeAudioAvail: false,
        tapeChecked: false,
        gymCamOnline: true,
        withinRetention: true,
        daysLeft: 11,
        viewIsPreview: false,
      }),
    ).toEqual({
      mode: 'checking',
      disabled: true,
      label: '🔊 …',
      unavailableReason: 'Checking OptiPlex room audio…',
      showExpiryBanner: false,
      canBake: false,
    });

    // 5. Unavailable: expired (>14d), offline, or no room audio recorded
    expect(
      resolveClipSoundState({
        hasBaked: false,
        legacyMaybe: false,
        tapeAvail: false,
        tapeAudioAvail: false,
        tapeChecked: true,
        gymCamOnline: true,
        withinRetention: false,
        daysLeft: 0,
        viewIsPreview: false,
      }),
    ).toMatchObject({
      mode: 'unavailable',
      disabled: true,
      label: '🔇 No audio',
      unavailableReason: 'Room audio expired (>14d) — clip was saved silent',
    });

    expect(
      resolveClipSoundState({
        hasBaked: false,
        legacyMaybe: false,
        tapeAvail: false,
        tapeAudioAvail: false,
        tapeChecked: false,
        gymCamOnline: false,
        withinRetention: true,
        daysLeft: 9,
        viewIsPreview: false,
      }),
    ).toMatchObject({
      mode: 'unavailable',
      disabled: true,
      label: '🔇 No audio',
      unavailableReason: 'Connect to Gym Wi-Fi to preview room audio',
    });

    expect(
      resolveClipSoundState({
        hasBaked: false,
        legacyMaybe: false,
        tapeAvail: false,
        tapeAudioAvail: false,
        tapeChecked: true,
        gymCamOnline: true,
        withinRetention: true,
        daysLeft: 9,
        viewIsPreview: false,
      }),
    ).toMatchObject({
      mode: 'unavailable',
      disabled: true,
      label: '🔇 No audio',
      unavailableReason: 'No room audio recorded for this clip',
    });
  });

  it('resolves Export & Share audio state across Sound toggle, explicit override, legacy, preview, and silent clips', () => {
    // 1. Baked clip with Sound unchecked defaults to silent export (stripAudio=true)
    expect(
      resolveShareExportAudioState({
        hasBaked: true,
        legacyMaybe: false,
        viewIsPreview: false,
        soundPreviewOn: false,
        shareAudioOverride: null,
      }),
    ).toEqual({
      interactive: true,
      includeAudio: false,
      label: 'Include sound',
      statusText: '🔇 Silent MP4 (stripped)',
    });

    // 2. Baked clip with Sound checked defaults to exporting room audio
    expect(
      resolveShareExportAudioState({
        hasBaked: true,
        legacyMaybe: false,
        viewIsPreview: false,
        soundPreviewOn: true,
        shareAudioOverride: null,
      }),
    ).toEqual({
      interactive: true,
      includeAudio: true,
      label: 'Include sound',
      statusText: '🔊 Room audio',
    });

    // 3. Explicit Export & Share override overrides Sound preview state either way
    expect(
      resolveShareExportAudioState({
        hasBaked: true,
        legacyMaybe: false,
        viewIsPreview: false,
        soundPreviewOn: false,
        shareAudioOverride: true,
      }),
    ).toEqual({
      interactive: true,
      includeAudio: true,
      label: 'Include sound',
      statusText: '🔊 Room audio',
    });
    expect(
      resolveShareExportAudioState({
        hasBaked: true,
        legacyMaybe: false,
        viewIsPreview: false,
        soundPreviewOn: true,
        shareAudioOverride: false,
      }),
    ).toEqual({
      interactive: true,
      includeAudio: false,
      label: 'Include sound',
      statusText: '🔇 Silent MP4 (stripped)',
    });

    // 4. Legacy clip maybe having audio: interactive toggle with original MP4 audio label when checked
    expect(
      resolveShareExportAudioState({
        hasBaked: false,
        legacyMaybe: true,
        viewIsPreview: false,
        soundPreviewOn: true,
        shareAudioOverride: null,
      }),
    ).toEqual({
      interactive: true,
      includeAudio: true,
      label: 'Include sound',
      statusText: '🔊 Original MP4 audio',
    });

    // 5. Silent clip: non-interactive; nudges + Bake Audio when previewing 14d tape audio
    expect(
      resolveShareExportAudioState({
        hasBaked: false,
        legacyMaybe: false,
        viewIsPreview: false,
        soundPreviewOn: true,
        shareAudioOverride: null,
        tapeAudioAvail: true,
      }),
    ).toEqual({
      interactive: false,
      includeAudio: false,
      label: '',
      statusText: '🔇 Silent MP4 — tap + Bake Audio above to export sound',
    });
    expect(
      resolveShareExportAudioState({
        hasBaked: false,
        legacyMaybe: false,
        viewIsPreview: false,
        soundPreviewOn: false,
        shareAudioOverride: null,
        tapeAudioAvail: false,
      }),
    ).toEqual({
      interactive: false,
      includeAudio: false,
      label: '',
      statusText: '🔇 Silent MP4 — safe to share',
    });

    // 6. Temp angle preview is always silent regardless of override
    expect(
      resolveShareExportAudioState({
        hasBaked: true,
        legacyMaybe: false,
        viewIsPreview: true,
        soundPreviewOn: true,
        shareAudioOverride: true,
      }),
    ).toEqual({
      interactive: false,
      includeAudio: false,
      label: '',
      statusText: '🔇 Temp angle preview — silent MP4',
    });
  });

  it('brackets sets between neighboring linked workout sets and prioritizes unlinked orphan saved clips', () => {
    const t0 = 1_796_168_700_000;
    const sec = (s: number) => t0 + s * 1000;
    const triEx = {
      exId: 'tricep',
      ss: false,
      sets: [{ id: '1s1', kind: 'n', done: true, at: sec(120), vids: ['v_1s1'] }],
    };
    const ohpEx = {
      exId: 'ohp',
      ss: true,
      sets: [
        { id: '2a1', kind: 'n', done: true, at: sec(305), vids: ['v_2a1'] },
        { id: '2a2', kind: 'n', done: true, at: sec(977), vids: ['v_2a2'] },
        { id: '2a3', kind: 'n', done: true, at: sec(1597), vids: ['v_2a3'] },
      ],
    };
    const latEx = {
      exId: 'lat',
      ss: false,
      sets: [
        { id: '2b1', kind: 'n', done: true, at: sec(1320), vids: [] }, // batch-checked late!
        { id: '2b2', kind: 'n', done: true, at: sec(1322), vids: ['v_2b2'] },
        { id: '2b3', kind: 'n', done: true, at: sec(1955), vids: [] },
      ],
    };
    const flyEx = {
      exId: 'fly',
      ss: true,
      sets: [
        { id: '3a1', kind: 'n', done: true, at: sec(2036), vids: ['v_3a1'] },
      ],
    };
    const rowEx = {
      exId: 'row',
      ss: false,
      sets: [{ id: '3b1', kind: 'n', done: false, vids: [] }],
    };
    const session = { startMs: t0, endMs: null, exs: [triEx, ohpEx, latEx, flyEx, rowEx] };
    const videos = new Map([
      ['v_1s1', { clipStartMs: sec(65), clipEndMs: sec(115), camera: 'Rack Cam', lanUrl: '/clips/tri1.mp4', fileName: 'tri1.mp4' }],
      ['v_2a1', { clipStartMs: sec(264), clipEndMs: sec(305), camera: 'Smith Cam', lanUrl: '/clips/ohp1.mp4', fileName: 'ohp1.mp4' }],
      ['v_2a2', { clipStartMs: sec(937), clipEndMs: sec(977), camera: 'Smith Cam', lanUrl: '/clips/ohp2.mp4', fileName: 'ohp2.mp4' }],
      ['v_2b2', { clipStartMs: sec(1233), clipEndMs: sec(1270), camera: 'Rack Cam', lanUrl: '/clips/lat2.mp4', fileName: 'lat2.mp4' }],
      ['v_2a3', { clipStartMs: sec(1562), clipEndMs: sec(1597), camera: 'Smith Cam', lanUrl: '/clips/ohp3.mp4', fileName: 'ohp3.mp4' }],
      ['v_3a1', { clipStartMs: sec(1991), clipEndMs: sec(2036), camera: 'Fly Machine Cam', lanUrl: '/clips/fly1.mp4', fileName: 'fly1.mp4' }],
    ]);

    const nameOf = (id: string) => ({ tricep: 'Triceps Hold', ohp: 'Overhead Press', lat: 'Lat Pulldown', fly: 'Chest Fly', row: 'Cable Row' }[id] ?? id);

    // Lat Pulldown Set 1 was batch-checked right alongside Set 2 -> brackets between 2A S1 (305s) and 2A S2 (937s)
    const br1 = computeSetBracketContext(session, latEx, 0, nameOf, 0, videos, sec(0), sec(2300));
    expect(br1.prevAnchor?.label).toBe('2A S1');
    expect(br1.nextAnchor?.label).toBe('2A S2');
    expect(br1.bracketStartMs).toBe(sec(305 - 45));
    expect(br1.bracketEndMs).toBe(sec(937 + 45));

    const tl = {
      bursts: [
        { startMs: sec(260), endMs: sec(310), durationSec: 50, peakEnergy: 12 }, // belongs to 2A S1 on Smith/shared window
        { startMs: sec(1230), endMs: sec(1275), durationSec: 45, peakEnergy: 14 }, // already owned by 2B S2
        { startMs: sec(1895), endMs: sec(1950), durationSec: 55, peakEnergy: 18 }, // Lat Pulldown Set 3 unclaimed bout!
      ],
      bursts30: [],
      savedClips: [
        {
          fileName: 'Upper_2_190623_489806.mp4',
          camera: 'Rack Cam',
          lanUrl: '/clips/2026-12-01/Upper_2_190623_489806.mp4',
          startMs: sec(683),
          endMs: sec(725),
          durationSec: 42,
        },
        {
          fileName: 'lat2.mp4',
          camera: 'Rack Cam',
          lanUrl: '/clips/lat2.mp4',
          startMs: sec(1233),
          endMs: sec(1270),
          durationSec: 37,
        },
      ],
    };
    const linkedRefs = new Set(['/clips/ohp1.mp4', '/clips/ohp2.mp4', '/clips/lat2.mp4', '/clips/ohp3.mp4', '/clips/fly1.mp4']);
    const cands1 = buildTimelineCandidates(tl, 'Rack Cam', br1, linkedRefs);
    expect(cands1.bestIdx).toBeGreaterThanOrEqual(0);
    expect(cands1.candidates[cands1.bestIdx].kind).toBe('saved_orphan');
    expect(cands1.candidates[cands1.bestIdx].savedClip?.fileName).toBe('Upper_2_190623_489806.mp4');

    // Lat Pulldown Set 3 -> brackets between 2A S3 (1597s) and 3A S1 (1991s) and picks the 1895..1950 burst
    const br3 = computeSetBracketContext(session, latEx, 2, nameOf, 0, videos, sec(0), sec(2300));
    expect(br3.prevAnchor?.label).toBe('2A S3');
    expect(br3.nextAnchor?.label).toBe('3A S1');
    // Default (verified-lifts-only) keeps only the unattached orphan clip and omits raw motion bursts
    const cands3Default = buildTimelineCandidates(tl, 'Rack Cam', br3, linkedRefs);
    expect(cands3Default.candidates.every((c) => c.kind !== 'burst')).toBe(true);
    expect(cands3Default.candidates).toHaveLength(1);
    expect(cands3Default.candidates[0].kind).toBe('saved_orphan');

    // Explicit opt-in includeRawMotion: true exposes motion bursts for manual inspection
    const cands3 = buildTimelineCandidates(tl, 'Rack Cam', br3, linkedRefs, [], { includeRawMotion: true });
    expect(cands3.candidates.some((c) => c.kind === 'burst' && c.startMs === sec(1895))).toBe(true);

    // Handle drag clamps strictly to [3s .. 120s] within tape bounds
    expect(dragScrubTrimHandle(100_000, 140_000, 999_000, 'in', 80_000, 200_000)).toEqual({
      inMs: 137_000,
      outMs: 140_000,
      cursorMs: 137_000,
    });
    expect(dragScrubTrimHandle(100_000, 140_000, 250_000, 'out', 80_000, 260_000)).toEqual({
      inMs: 100_000,
      outMs: 220_000,
      cursorMs: 220_000,
    });
  });

  it('resolves stage play source (instant saved orphan vs trimmed tape stream) and wires native proxy', () => {
    const orphan = {
      camera: 'Smith Wide',
      lanUrl: '/clips/2026-12-04/Pull-Up_175621.mp4',
      hasAudio: true,
    };
    expect(resolveStagePlaySource({
      selectedCam: 'smith wide',
      orphan,
      selectionEdited: false,
    })).toEqual({
      kind: 'saved',
      lanUrl: '/clips/2026-12-04/Pull-Up_175621.mp4',
      hasAudio: true,
    });

    expect(resolveStagePlaySource({
      selectedCam: 'Smith Wide',
      orphan: { ...orphan, hasAudio: false },
      selectionEdited: false,
    })).toEqual({
      kind: 'saved',
      lanUrl: '/clips/2026-12-04/Pull-Up_175621.mp4',
      hasAudio: false,
    });

    // Edited window, camera mismatch, missing orphan, or forced tape fallback -> tape stream
    expect(resolveStagePlaySource({ selectedCam: 'Smith Wide', orphan, selectionEdited: true })).toEqual({ kind: 'tape' });
    expect(resolveStagePlaySource({ selectedCam: 'Rack Cam', orphan, selectionEdited: false })).toEqual({ kind: 'tape' });
    expect(resolveStagePlaySource({ selectedCam: 'Smith Wide', orphan: null, selectionEdited: false })).toEqual({ kind: 'tape' });
    expect(resolveStagePlaySource({ selectedCam: 'Smith Wide', orphan, selectionEdited: false, forceTape: true })).toEqual({ kind: 'tape' });

    // Regression guard: native APK WebView (https://localhost) must proxy LAN HTTP streams through LocalMediaServer
    const videoSrc = readFileSync(resolve(process.cwd(), 'src/ui/lifts/video.ts'), 'utf8');
    const stagePlayBlock = videoSrc.slice(videoSrc.indexOf('const startStagePlay'), videoSrc.indexOf('const requestImmediateScrubFrame'));
    expect(stagePlayBlock).toContain('getPlayableNativeVideoUrl');
    expect(stagePlayBlock).toContain('resolveStagePlaySource');

    const compareBlock = videoSrc.slice(videoSrc.indexOf('const resolvePlayUrl = async'), videoSrc.indexOf('const leftInfo ='));
    expect(compareBlock).toContain('getPlayableNativeVideoUrl');

    const localMediaSrc = readFileSync(
      resolve(process.cwd(), 'android/app/src/main/java/com/froriep/armoryfit/LocalMediaServer.java'),
      'utf8',
    );
    expect(localMediaSrc).toContain('headersSent');
    expect(localMediaSrc).toContain('out.flush()');
  });

  it('produces readable shortExerciseName labels, ignores late-click timestamps when out of workout order, and prioritizes smart_set candidates', () => {
    expect(shortExerciseName('Smith Machine Bulgarian Split Squat')).toBe('Split Squat');
    expect(shortExerciseName('Standing Calf Raise')).toBe('Calf Raise');
    expect(shortExerciseName('Leg machine sit up')).toBe('Sit-Up');
    expect(shortExerciseName('Cable Triceps Pushdown')).toBe('Pushdown');
    expect(shortExerciseName('Triceps Isometric Hold')).toBe('Tri Iso');

    const t0 = 1_796_693_880_000;
    const sec = (s: number) => t0 + s * 1000;
    const dlEx = {
      exId: 'deadlift',
      ss: false,
      sets: [
        { id: 'dl1', kind: 'n', done: true, at: sec(100), vids: ['v_dl1'] },
      ],
    };
    const bssEx = {
      exId: 'smith-machine-bulgarian-split-squat',
      ss: false,
      sets: [
        { id: 'bss1', kind: 'n', done: true, at: sec(300), vids: ['v_bss1'] },
        // User forgot to click Set 2 and clicked it way later AFTER Calf Raise Set 1!
        { id: 'bss2', kind: 'n', done: true, at: sec(950), vids: [] },
        { id: 'bss3', kind: 'n', done: true, at: sec(640), vids: ['v_bss3'] },
      ],
    };
    const calfEx = {
      exId: 'standing-calf-raise',
      ss: true,
      sets: [{ id: 'calf1', kind: 'n', done: true, at: sec(920), vids: ['v_calf1'] }],
    };
    const sess = { startMs: t0, endMs: null, exs: [dlEx, bssEx, calfEx] };
    const videos = new Map([
      ['v_dl1', { clipStartMs: sec(65), clipEndMs: sec(95), camera: 'Rack Cam', lanUrl: '/clips/dl1.mp4', fileName: 'dl1.mp4' }],
      ['v_bss1', { clipStartMs: sec(255), clipEndMs: sec(295), camera: 'Smith Cam', lanUrl: '/clips/bss1.mp4', fileName: 'bss1.mp4' }],
      ['v_bss3', { clipStartMs: sec(590), clipEndMs: sec(635), camera: 'Smith Cam', lanUrl: '/clips/bss3.mp4', fileName: 'bss3.mp4' }],
      ['v_calf1', { clipStartMs: sec(875), clipEndMs: sec(915), camera: 'Smith Cam', lanUrl: '/clips/calf1.mp4', fileName: 'calf1.mp4' }],
    ]);
    const nameOf = (id: string) => ({
      deadlift: 'Deadlift',
      'smith-machine-bulgarian-split-squat': 'Smith Machine Bulgarian Split Squat',
      'standing-calf-raise': 'Standing Calf Raise',
    }[id] ?? id);

    // Even though bss2.at is 950s (after bss3 and calf1), workout-order bracketing traps it strictly between bss1 (295s) and bss3 (590s)!
    const br = computeSetBracketContext(sess, bssEx, 1, nameOf, 0, videos, sec(0), sec(1100));
    expect(br.prevAnchor?.displayLabel).toBe('Split Squat S1');
    expect(br.nextAnchor?.displayLabel).toBe('Split Squat S3');
    expect(br.bracketStartMs).toBe(sec(295 - 45));
    expect(br.bracketEndMs).toBe(sec(590 + 45));
    expect(br.linkedSpans.some((sp) => sp.displayTag === 'Calf Raise S1')).toBe(true);

    // Smart sets appear as smart_set candidates ahead of raw motion bursts
    const tl = {
      bursts: [{ startMs: sec(415), endMs: sec(485), durationSec: 70, peakEnergy: 18 }],
      bursts30: [],
      savedClips: [],
    };
    const smart = [
      { startMs: sec(425), endMs: sec(460), durationSec: 35, camera: 'Smith Cam', source: 'equipment', repCount: 10, note: 'Bar · ~10 reps' },
      { startMs: sec(415), endMs: sec(485), durationSec: 70, camera: 'Smith Cam', source: 'motion', note: 'Motion' },
    ];
    const res = buildTimelineCandidates(tl, 'Smith Cam', br, new Set(), smart);
    expect(res.candidates).toHaveLength(1);
    expect(res.candidates[0].kind).toBe('smart_set');
    expect(res.candidates[0].note).toBe('Bar · ~10 reps');
    expect(res.bestIdx).toBe(0);

    // Non-explicit raw bursts stay excluded
    const resNoRaw = buildTimelineCandidates(
      { bursts: [{ startMs: sec(10), endMs: sec(35), durationSec: 25, peakEnergy: 12 }], bursts30: [], savedClips: [] },
      'Smith Cam',
      br,
      new Set(),
      [],
    );
    expect(resNoRaw.candidates).toHaveLength(0);
  });

  it('ranks verified lifts session-wide, formats AI & local labels, and wires POST detect/identify/reconcile cleanly', async () => {
    const t0 = 1_796_693_880_000;
    const sec = (s: number) => t0 + s * 1000;
    const br = computeSetBracketContext(
      { startMs: t0, endMs: null, exs: [{ exId: 'barbell-bench-press', ss: false, sets: [{ id: 's1', kind: 'n', done: true, at: sec(900), vids: [] }] }] },
      { exId: 'barbell-bench-press', ss: false, sets: [{ id: 's1', kind: 'n', done: true, at: sec(900), vids: [] }] },
      0,
      () => 'Barbell Bench Press',
      0,
      new Map(),
      sec(0),
      sec(1200),
    );
    const tl = {
      bursts: [{ startMs: sec(870), endMs: sec(900), durationSec: 30, peakEnergy: 20 }],
      bursts30: [],
      savedClips: [],
    };
    const smart = [
      {
        id: 'w1',
        camera: 'Rack Cam',
        startMs: sec(100),
        endMs: sec(130),
        durationSec: 30,
        source: 'pose_lift',
        repCount: 10,
        aiIdentified: true,
        isWarmup: true,
        exId: 'barbell-bench-press',
        exName: 'Barbell Bench Press',
        weightLb: 135,
        matchScore: 45,
      },
      {
        id: 'work1',
        camera: 'Rack Cam',
        startMs: sec(200),
        endMs: sec(232),
        durationSec: 32,
        source: 'pose_lift',
        repCount: 10,
        aiIdentified: true,
        isWarmup: false,
        exId: 'barbell-bench-press',
        exName: 'Barbell Bench Press',
        weightLb: 225,
        matchScore: 95,
      },
    ];
    const built = buildTimelineCandidates(tl, 'Rack Cam', br, new Set(), smart, {
      targetExId: 'barbell-bench-press',
      targetExName: 'Barbell Bench Press',
      targetReps: 10,
      targetWeightLb: 225,
    });
    expect(built.candidates).toHaveLength(2);
    expect(built.candidates[built.bestIdx].id).toBe('work1');
    expect(formatCandidateLabel(built.candidates[0])).toEqual({ title: 'Bench · 135 lb × 10', badge: 'Warm-up' });
    expect(formatCandidateLabel(built.candidates[1])).toEqual({ title: 'Bench · 225 lb × 10', badge: 'Match' });

    // Local verified lift label (not yet AI-identified)
    expect(formatCandidateLabel({
      id: 'loc1',
      kind: 'smart_set',
      startMs: sec(300),
      endMs: sec(325),
      durationSec: 25,
      peakEnergy: 30,
      inBracket: true,
      ownerTag: null,
      source: 'pose_lift',
      posture: 'supine',
      repCount: 8,
      matchScore: 35,
    })).toEqual({ title: '~8 reps · supine', badge: 'Match' });

    // Saved orphan with exercise name
    expect(formatCandidateLabel({
      id: 'orp1',
      kind: 'saved_orphan',
      startMs: sec(400),
      endMs: sec(430),
      durationSec: 30,
      peakEnergy: 99,
      inBracket: true,
      ownerTag: null,
      savedClip: {
        fileName: 'Smith_Incline.mp4',
        camera: 'Smith Cam',
        lanUrl: '/clips/Smith_Incline.mp4',
        startMs: sec(400),
        endMs: sec(430),
        durationSec: 30,
        exName: 'Smith Machine Incline Press',
      },
    })).toEqual({ title: 'Saved · Incline Press · 30s', badge: 'Saved' });

    // detectSmartSets uses POST /api/sets/detect and does NOT fall back to /api/bursts on failure
    updateSettings({ gymCamEnabled: true, gymCamUrl: 'http://192.168.1.152:8766' });
    gymCam.online = true;
    const seenUrls: string[] = [];
    const seenMethods: string[] = [];
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      seenUrls.push(url);
      seenMethods.push(init?.method || 'GET');
      if (url.endsWith('/api/sets/detect')) {
        return { ok: false, status: 500, json: async () => ({}) } as Response;
      }
      if (url.endsWith('/api/sets/identify')) {
        return { ok: true, status: 200, json: async () => ({ ok: false, quotaPaused: true, error: 'Spend cap', results: [] }) } as Response;
      }
      if (url.endsWith('/api/session/reconcile')) {
        return { ok: true, status: 200, json: async () => ({ ok: true, queued: true }) } as Response;
      }
      return { ok: true, status: 200, json: async () => ({}) } as Response;
    });
    vi.stubGlobal('fetch', fetchMock);
    try {
      const det = await gymCam.detectSmartSets('s_test', { camera: 'Smith Cam', exId: 'barbell-bench-press', targetReps: 10 });
      expect(det).toEqual([]);
      expect(seenUrls.some((u) => u.includes('/api/bursts'))).toBe(false);
      expect(seenMethods[0]).toBe('POST');

      const idRes = await gymCam.identifySmartSets('s_test', {
        camera: 'Smith Cam',
        candidates: [{ startMs: sec(10), endMs: sec(40) }],
        workoutExercises: [{ exId: 'barbell-bench-press', exName: 'Barbell Bench Press' }],
      });
      expect(idRes.ok).toBe(false);
      expect(idRes.quotaPaused).toBe(true);

      // reconcileSessionClips skips when all working sets already have clips
      seenUrls.length = 0;
      const skipped = await gymCam.reconcileSessionClips({
        id: 's_ok',
        name: 'Upper',
        routineId: null,
        eventId: null,
        startMs: t0,
        endMs: t0 + 100_000,
        status: 'done',
        started: true,
        rpe: null,
        bwKg: 88,
        exs: [{ uid: 'e1', exId: 'barbell-bench-press', sets: [{ id: 'st1', w: 100, r: 10, done: true, kind: 'n', vids: ['v1'] }] }],
      });
      expect(skipped).toBe(false);
      expect(seenUrls).toHaveLength(0);

      // reconcileSessionClips posts when a completed working set has no clip
      const queued = await gymCam.reconcileSessionClips({
        id: 's_miss',
        name: 'Upper',
        routineId: null,
        eventId: null,
        startMs: t0,
        endMs: t0 + 100_000,
        status: 'done',
        started: true,
        rpe: null,
        bwKg: 88,
        exs: [{ uid: 'e1', exId: 'barbell-bench-press', sets: [{ id: 'st1', w: 100, r: 10, done: true, kind: 'n', vids: [] }] }],
      });
      expect(queued).toBe(true);
      expect(seenUrls.some((u) => u.endsWith('/api/session/reconcile'))).toBe(true);

      // maxStartMs filters out post-check lifts by default & reports hiddenAfterCount; includeAfterCheck restores them
      const withLater = [
        ...smart,
        {
          id: 'after1',
          camera: 'Rack Cam',
          startMs: sec(950),
          endMs: sec(980),
          durationSec: 30,
          source: 'pose_lift',
          repCount: 10,
          posture: 'supine',
          note: '~10 reps · supine',
        },
      ];
      const filtered = buildTimelineCandidates(tl, 'Rack Cam', br, new Set(), withLater, {
        maxStartMs: sec(915),
        includeAfterCheck: false,
      });
      expect(filtered.hiddenAfterCount).toBe(1);
      expect(filtered.candidates.some((c) => c.id === 'after1')).toBe(false);
      const shown = buildTimelineCandidates(tl, 'Rack Cam', br, new Set(), withLater, {
        maxStartMs: sec(915),
        includeAfterCheck: true,
      });
      expect(shown.hiddenAfterCount).toBe(0);
      expect(shown.candidates.some((c) => c.id === 'after1')).toBe(true);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('cancels in-flight auto-clip scan on server when unchecking a saving set', async () => {
    updateSettings({ gymCamEnabled: true, gymCamAutoClipUnarmed: true, gymCamUrl: 'http://192.168.1.152:8766' });
    gymCam.online = true;
    const calls: Array<{ url: string; body: Record<string, unknown> }> = [];
    let resolveAuto!: (val: unknown) => void;
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      const body = init?.body ? JSON.parse(String(init.body)) : {};
      calls.push({ url, body });
      if (url.endsWith('/api/clip/auto-recent')) {
        return await new Promise((resolve) => {
          resolveAuto = resolve;
        });
      }
      return { ok: true, json: async () => ({ ok: true }) };
    });
    vi.stubGlobal('fetch', fetchMock);
    try {
      const se = {
        uid: 'u_fly',
        exId: 'chest-fly-machine',
        sets: [{ id: 'set_fly_1', w: 45, r: 15, done: true, at: Date.now(), kind: 'n' as const }],
      };
      const sess = {
        id: 'sess_undo_inflight',
        camSessionId: 'cam_undo_1',
        name: 'Upper 2',
        routineId: null,
        eventId: null,
        startMs: Date.now() - 60_000,
        endMs: null,
        status: 'active' as const,
        bwKg: 88.5,
        rpe: null,
        exs: [se],
      };
      const pending = gymCam.autoClipRecent(sess, se, se.sets[0], ['Fly Machine Cam']);
      await new Promise((r) => setTimeout(r, 10));
      expect(gymCam.isSaving('set_fly_1')).toBe(true);

      gymCam.detachSetClipsForUndo(sess, se, se.sets[0]);
      await new Promise((r) => setTimeout(r, 10));

      const cancelCall = calls.find((c) => c.url.endsWith('/api/clip/cancel'));
      expect(cancelCall).toBeTruthy();
      expect(cancelCall?.body).toEqual({
        sessionId: 'cam_undo_1',
        setId: 'set_fly_1',
      });
      expect(gymCam.isSaving('set_fly_1')).toBe(false);

      resolveAuto?.({ ok: true, json: async () => ({ ok: true, skipped: true, reason: 'cancelled' }) });
      const res = await pending;
      expect(res).toEqual([]);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('distinguishes timeline connection/HTTP/timeout errors from genuinely empty sessions', async () => {
    updateSettings({ gymCamEnabled: true, gymCamUrl: 'http://192.168.1.152:8766' });
    gymCam.online = false;
    const offRes = await gymCam.getTapeTimelineResult('sess_1', 'Smith Cam');
    expect(offRes).toEqual({
      ok: false,
      reason: 'offline',
      error: 'OptiPlex offline — check home Wi-Fi or Tailscale',
    });

    gymCam.online = true;
    try {
      vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ error: 'DVR busy' }), { status: 503 })));
      const httpRes = await gymCam.getTapeTimelineResult('sess_1', 'Smith Cam');
      expect(httpRes).toEqual({ ok: false, reason: 'http', error: 'DVR busy' });

      vi.stubGlobal(
        'fetch',
        vi.fn(async () => {
          const err = new Error('aborted');
          err.name = 'AbortError';
          throw err;
        }),
      );
      const toRes = await gymCam.getTapeTimelineResult('sess_1', 'Smith Cam');
      expect(toRes).toEqual({ ok: false, reason: 'timeout', error: 'OptiPlex timed out loading timeline' });

      vi.stubGlobal(
        'fetch',
        vi.fn(async () => new Response(JSON.stringify({ ok: true, camera: 'Smith Cam', minMs: 0, maxMs: 0, segmentCount: 0, activity: [], bursts30: [] }), { status: 200 })),
      );
      const emptyRes = await gymCam.getTapeTimelineResult('sess_1', 'Smith Cam');
      expect(emptyRes.ok).toBe(true);
      if (emptyRes.ok) expect(emptyRes.timeline.segmentCount).toBe(0);
    } finally {
      gymCam.online = false;
      vi.unstubAllGlobals();
    }
  });

  it('preserves server error message when saveWindowClipResult fails on HTTP 504/404', async () => {
    updateSettings({ gymCamEnabled: true, gymCamUrl: 'http://192.168.1.152:8766' });
    gymCam.online = true;
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        new Response(JSON.stringify({ ok: false, errorCode: 'encode_timeout', error: 'Clip encode timed out after 120s' }), {
          status: 504,
          headers: { 'Content-Type': 'application/json' },
        }),
      ),
    );
    try {
      const target = {
        session: { id: 'sess_clip_err', name: 'Upper 1', routineId: null, eventId: null, startMs: 1000, endMs: null, status: 'active' as const, exs: [], rpe: null, bwKg: null },
        se: { uid: 'se_row', exId: 'smith-machine-row', sets: [{ id: 's3', w: 135, r: 10, done: true, kind: 'n' as const }] },
        set: { id: 's3', w: 135, r: 10, done: true, kind: 'n' as const },
      };
      const res = await gymCam.saveWindowClipResult(target, 'Smith Cam', 10_000, 32_000);
      expect(res).toEqual({ meta: null, error: 'Clip encode timed out after 120s' });
    } finally {
      gymCam.online = false;
      vi.unstubAllGlobals();
    }
  });

  it('saves all assigned camera angles when saveWindowClipResult receives an array', async () => {
    updateSettings({ gymCamEnabled: true, gymCamUrl: 'http://192.168.1.152:8766' });
    gymCam.online = true;
    const postedBodies: Record<string, unknown>[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_url: string, init?: RequestInit) => {
        if (init?.body) postedBodies.push(JSON.parse(String(init.body)) as Record<string, unknown>);
        return new Response(
          JSON.stringify({
            ok: true,
            lanUrl: '/clips/2026-12-11/row_smith.mp4',
            fileName: 'row_smith.mp4',
            camera: 'Smith Cam',
            durationSec: 23,
            clips: [
              { lanUrl: '/clips/2026-12-11/row_smith.mp4', fileName: 'row_smith.mp4', camera: 'Smith Cam', durationSec: 23, hasAudio: true },
              { lanUrl: '/clips/2026-12-11/row_wide.mp4', fileName: 'row_wide.mp4', camera: 'Smith Wide', durationSec: 23, hasAudio: true },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }),
    );
    const prevSetVids: string[] = [];
    try {
      const setObj = { id: 's3_multi', w: 160, r: 10, done: true, kind: 'n' as const, vids: prevSetVids };
      const seObj = { uid: 'se_row_m', exId: 'smith-machine-row', sets: [setObj] };
      const sessObj = {
        id: 'sess_clip_multi',
        name: 'Upper 1',
        routineId: null,
        eventId: null,
        startMs: 1000,
        endMs: null,
        status: 'active' as const,
        exs: [seObj],
        rpe: null,
        bwKg: null,
      };
      const res = await gymCam.saveWindowClipResult(
        { session: sessObj, se: seObj, set: setObj },
        ['Smith Cam', 'Smith Wide'],
        10_000,
        33_000,
      );
      expect(postedBodies[0].cameras).toEqual(['Smith Cam', 'Smith Wide']);
      expect(res.metas?.length).toBe(2);
      expect(res.meta?.camera).toBe('Smith Cam');
      expect(setObj.vids.length).toBe(2);
    } finally {
      gymCam.online = false;
      vi.unstubAllGlobals();
    }
  });

  it('syncPendingAttachments attaches multi-angle backfilled clips, handles unattach, and avoids duplicate vids', async () => {
    const origFetch = globalThis.fetch;
    const origSettings = getSettings();
    const sessions = lifts.sessions;
    const addSpy = vi.mocked(lifts.addVideo);
    const delSpy = vi.mocked(lifts.deleteVideo);
    const saveSessSpy = vi.mocked(lifts.saveSession);
    sessions.clear();
    addSpy.mockClear();
    delSpy.mockClear();
    saveSessSpy.mockClear();

    const set1 = { id: 'st_pu_1', w: 0, r: 10, done: true, kind: 'n' as const, vids: [] as string[] };
    const set2 = { id: 'st_old', w: 50, r: 12, done: true, kind: 'n' as const, vids: ['vid_st_old_rack_cam'] };
    const sess = {
      id: 'sess_bf_1',
      name: 'Upper 1',
      routineId: null,
      eventId: null,
      startMs: 1_000_000,
      endMs: 2_000_000,
      status: 'done' as const,
      exs: [
        { uid: 'se_pu', exId: 'pull-up', sets: [set1] },
        { uid: 'se_sp', exId: 'seated-dumbbell-shoulder-press', sets: [set2] },
      ],
      rpe: 6,
      bwKg: 88,
    };
    sessions.set('sess_bf_1', sess as never);

    const ackCalls: Array<{ ids?: string[]; unattachIds?: string[] }> = [];
    try {
      updateSettings({ gymCamEnabled: true, gymCamUrl: 'http://192.168.1.152:8766' });
      gymCam.online = true;

      globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.endsWith('/api/clips/pending-attach')) {
          return new Response(
            JSON.stringify({
              ok: true,
              attachments: [
                {
                  id: 'vid_st_pu_1_smith_wide',
                  sessionId: 'sess_bf_1',
                  exId: 'pull-up',
                  setId: 'st_pu_1',
                  camera: 'Smith Wide',
                  fileName: 'Pull-Up_190738_5c7576.mp4',
                  lanUrl: 'http://192.168.1.152:8766/clips/2026-12-11/Pull-Up_190738_5c7576.mp4',
                  durationSec: 22,
                  bytes: 36_000_000,
                  hasAudio: true,
                },
                {
                  id: 'vid_st_pu_1_smith_cam',
                  sessionId: 'sess_bf_1',
                  exId: 'pull-up',
                  setId: 'st_pu_1',
                  camera: 'Smith Cam',
                  fileName: 'Pull-Up_190738_1f9cae.mp4',
                  lanUrl: 'http://192.168.1.152:8766/clips/2026-12-11/Pull-Up_190738_1f9cae.mp4',
                  durationSec: 22,
                  bytes: 35_000_000,
                  hasAudio: true,
                },
              ],
              unattach: [
                {
                  id: 'un_vid_st_old_rack_cam_1',
                  sessionId: 'sess_bf_1',
                  setId: 'st_old',
                  videoId: 'vid_st_old_rack_cam',
                },
              ],
            }),
            { status: 200 },
          );
        }
        if (url.endsWith('/api/clips/pending-attach/ack')) {
          ackCalls.push(JSON.parse(String(init?.body || '{}')));
          return new Response(JSON.stringify({ ok: true }), { status: 200 });
        }
        return new Response('{}', { status: 404 });
      }) as unknown as typeof fetch;

      const count1 = await gymCam.syncPendingAttachments();
      expect(count1).toBe(3);
      expect(set1.vids).toEqual(['vid_st_pu_1_smith_wide', 'vid_st_pu_1_smith_cam']);
      expect(set2.vids).toEqual([]);
      expect(addSpy).toHaveBeenCalledTimes(2);
      expect(delSpy).toHaveBeenCalledWith('vid_st_old_rack_cam', true);
      expect(ackCalls[0]).toEqual({
        ids: ['vid_st_pu_1_smith_wide', 'vid_st_pu_1_smith_cam'],
        unattachIds: ['un_vid_st_old_rack_cam_1'],
      });

      // Calling a second time with same payload must NOT duplicate vids
      await gymCam.syncPendingAttachments();
      expect(set1.vids).toEqual(['vid_st_pu_1_smith_wide', 'vid_st_pu_1_smith_cam']);

      // When a different pending attachment ID points to an already-attached fileName / lanUrl, dedup and still ack
      const origVideosGet = lifts.videos.get;
      (lifts.videos as unknown as { get: (id: string) => unknown }).get = (id: string) => {
        if (id === 'vid_st_pu_1_smith_wide') {
          return {
            id,
            sessionId: 'sess_bf_1',
            exId: 'pull-up',
            setId: 'st_pu_1',
            fileName: 'Pull-Up_190738_5c7576.mp4',
            lanUrl: 'http://192.168.1.152:8766/clips/2026-12-11/Pull-Up_190738_5c7576.mp4',
          };
        }
        return origVideosGet.call(lifts.videos, id);
      };
      ackCalls.length = 0;
      addSpy.mockClear();
      globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.endsWith('/api/clips/pending-attach')) {
          return new Response(JSON.stringify({
            ok: true,
            attachments: [{
              id: 'auto_st_pu_1_dup',
              sessionId: 'sess_bf_1',
              exId: 'pull-up',
              setId: 'st_pu_1',
              camera: 'Smith Wide',
              fileName: 'Pull-Up_190738_5c7576.mp4',
              lanUrl: '/clips/2026-12-11/Pull-Up_190738_5c7576.mp4',
              durationSec: 22,
              bytes: 36_000_000,
              hasAudio: true,
            }],
            unattach: [],
          }), { status: 200 });
        }
        if (url.endsWith('/api/clips/pending-attach/ack')) {
          ackCalls.push(JSON.parse(String(init?.body || '{}')));
          return new Response(JSON.stringify({ ok: true }), { status: 200 });
        }
        return new Response('{}', { status: 404 });
      }) as unknown as typeof fetch;

      await gymCam.syncPendingAttachments();
      expect(set1.vids).toEqual(['vid_st_pu_1_smith_wide', 'vid_st_pu_1_smith_cam']);
      expect(addSpy).not.toHaveBeenCalled();
      expect(ackCalls[0]).toEqual({ ids: ['auto_st_pu_1_dup'], unattachIds: [] });
      (lifts.videos as unknown as { get: (id: string) => unknown }).get = origVideosGet;
    } finally {
      sessions.clear();
      addSpy.mockClear();
      delSpy.mockClear();
      saveSessSpy.mockClear();
      gymCam.online = false;
      globalThis.fetch = origFetch;
      updateSettings({ gymCamEnabled: origSettings.gymCamEnabled, gymCamUrl: origSettings.gymCamUrl });
    }
  });

  it('autoClipRecent re-probes automatically when gymCam.online dropped during a brief OptiPlex outage', async () => {
    const origFetch = globalThis.fetch;
    const origSettings = getSettings();
    const seenUrls: string[] = [];
    try {
      updateSettings({
        gymCamEnabled: true,
        gymCamAutoClipUnarmed: true,
        gymCamUrl: 'http://192.168.1.152:8766',
      });
      gymCam.online = false;
      const set1 = { id: 'st_outage_1', w: 100, r: 8, done: true, at: Date.now(), kind: 'n' as const, vids: [] as string[] };
      const se = { uid: 'se_outage_1', exId: 'barbell-bench-press', sets: [set1] };
      const sess = {
        id: 'sess_outage_1',
        name: 'Upper 1',
        routineId: null,
        eventId: null,
        startMs: Date.now() - 60_000,
        endMs: null,
        status: 'active' as const,
        exs: [se],
        rpe: null,
        bwKg: 88.5,
      };
      (lifts.sessions as unknown as Map<string, unknown>).set(sess.id, sess);
      globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        seenUrls.push(url);
        if (url.includes('/api/ping')) {
          return new Response(
            JSON.stringify({
              service: 'armory-cam',
              serverEpochMs: Date.now(),
              recording: true,
              paused: false,
              retentionDays: 14,
              cameras: ['Rack Cam'],
            }),
            { status: 200 },
          );
        }
        if (url.includes('/api/clip/auto-recent')) {
          return new Response(
            JSON.stringify({
              ok: true,
              lanUrl: '/clips/2026-12-28/outage_recovery.mp4',
              fileName: 'outage_recovery.mp4',
              camera: 'Rack Cam',
              durationSec: 15,
              startMs: Date.now() - 15_000,
              endMs: Date.now(),
              bytes: 320_000,
              hasAudio: true,
            }),
            { status: 200 },
          );
        }
        return new Response('{}', { status: 404 });
      }) as unknown as typeof fetch;

      const saved = await gymCam.autoClipRecent(sess, se, set1, ['Rack Cam']);
      expect(gymCam.online).toBe(true);
      expect(seenUrls.some((u) => u.includes('/api/ping'))).toBe(true);
      expect(seenUrls.some((u) => u.includes('/api/clip/auto-recent'))).toBe(true);
      expect(saved).toHaveLength(1);
      expect(saved[0].fileName).toBe('outage_recovery.mp4');
    } finally {
      (lifts.sessions as unknown as Map<string, unknown>).delete('sess_outage_1');
      gymCam.online = false;
      globalThis.fetch = origFetch;
      updateSettings({
        gymCamEnabled: origSettings.gymCamEnabled,
        gymCamAutoClipUnarmed: origSettings.gymCamAutoClipUnarmed,
        gymCamUrl: origSettings.gymCamUrl,
      });
    }
  });
});
