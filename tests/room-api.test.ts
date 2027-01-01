import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  clampDenonVolAbs,
  displaysFirstForModality,
  formatRoomVol,
  inferRoomModality,
  isDisplayOn,
  isGymActive,
  isRoomAvailable,
  recommendedPresetForModality,
  resolveGymFanSlots,
  roomStore,
} from '../src/room/api';
import { gymCam } from '../src/lifts/gymCam';
import { wallboard } from '../src/wallboard/sync';

describe('Room API helpers and store', () => {
  beforeEach(() => {
    roomStore._resetForTest();
    gymCam.online = false;
    wallboard.relayOnline = false;
    vi.restoreAllMocks();
  });

  it('infers modalities cleanly and excludes Outdoor Ruck from Room availability', () => {
    expect(inferRoomModality('#/')).toBe('home');
    expect(inferRoomModality('#/airbike/p/free')).toBe('airbike');
    expect(inferRoomModality('#/spin/p/z2')).toBe('spin');
    expect(inferRoomModality('#/treadmill/p/4x4')).toBe('treadmill');
    expect(inferRoomModality('#/strength/session')).toBe('strength');
    expect(inferRoomModality('#/strength/hr', 'indoor')).toBe('ruck');
    expect(inferRoomModality('#/strength/hr', 'outdoor')).toBe('outdoor_ruck');

    expect(isRoomAvailable('home')).toBe(false);
    gymCam.online = true;
    expect(isRoomAvailable('home')).toBe(true);
    expect(isRoomAvailable('ruck')).toBe(true);
    expect(isRoomAvailable('outdoor_ruck')).toBe(false);
  });

  it('maps recommended presets and clamps volume up to MVMAX 80 (and custom max)', () => {
    expect(recommendedPresetForModality('airbike')).toBe('music_5ch');
    expect(recommendedPresetForModality('strength')).toBe('music_5ch');
    expect(recommendedPresetForModality('spin')).toBe('tv_movie');
    expect(recommendedPresetForModality('treadmill')).toBe('treadmill');
    expect(recommendedPresetForModality('ruck')).toBe('treadmill');
    expect(recommendedPresetForModality('home')).toBeNull();

    expect(clampDenonVolAbs(85, 80)).toBe(80);
    expect(clampDenonVolAbs(79, 78.5)).toBe(78.5);
    expect(clampDenonVolAbs(12, 80)).toBe(20);
    expect(clampDenonVolAbs(64.4, 80)).toBe(64.5);

    expect(formatRoomVol(80)).toEqual({ absText: '80', dbText: '0 dB' });
    expect(formatRoomVol(64.5)).toEqual({ absText: '64.5', dbText: '-15.5 dB' });
    expect(formatRoomVol(null)).toEqual({ absText: '--', dbText: '-- dB' });
  });

  it('prevents stale refresh from clobbering newer action state', async () => {
    let resolveRefresh!: (v: Response) => void;
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.includes('/api/room/state')) {
        return new Promise<Response>((res) => {
          resolveRefresh = res;
        });
      }
      return Promise.resolve(new Response(JSON.stringify({
        ok: true,
        blastGuarded: true,
        previousVolumeAbs: 76,
        guardedVolumeAbs: 65,
        message: 'Music 5ch · Blast-guard Vol 76 → 65',
        room: {
          ok: true,
          audio: { ok: true, power: 'ON', volumeAbs: 65, volumeDb: -15, volumeMaxAbs: 80, activePreset: 'music_5ch' },
          lights: [{ id: 'armory_lights', label: 'Gym Lights', type: 'toggle', on: true, available: true }],
          fans: [],
          displays: {
            hdmiOut: '1',
            mainTv: { label: 'Main TV', available: true },
            spinTv: { label: 'Spin TV', available: false },
            wallboard: { label: 'Wallboard', available: true },
          },
        },
      }), { status: 200 }));
    });

    const pRefresh = roomStore.refresh();
    const resAction = await roomStore.send({ domain: 'audio', action: 'preset', preset: 'music_5ch', blastGuard: true });
    expect(resAction.ok).toBe(true);
    expect(resAction.blastGuarded).toBe(true);
    expect(roomStore.state?.audio.activePreset).toBe('music_5ch');

    resolveRefresh(new Response(JSON.stringify({
      ok: true,
      audio: { ok: true, power: 'ON', volumeAbs: 76, volumeDb: -4, volumeMaxAbs: 80, activePreset: 'treadmill' },
      lights: [],
      fans: [],
      displays: { hdmiOut: '1', mainTv: { label: 'Main TV', available: true }, spinTv: { label: 'Spin TV', available: false }, wallboard: { label: 'Wallboard', available: true } },
    }), { status: 200 }));
    await pRefresh;

    // Stale refresh must NOT overwrite the newer action result
    expect(roomStore.state?.audio.activePreset).toBe('music_5ch');
    expect(roomStore.state?.audio.volumeAbs).toBe(65);
    fetchMock.mockRestore();
  });

  it('sends relative volume_step when volume is unknown and never drops rapid -3 taps', async () => {
    const sentPayloads: unknown[] = [];
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((input, init) => {
      const url = String(input);
      if (url.includes('/api/room/action')) {
        const body = JSON.parse(String(init?.body || '{}'));
        sentPayloads.push(body);
        const nextVol = body.action === 'volume_step' ? 55 + Number(body.delta || 0) : Number(body.value || 55);
        return Promise.resolve(new Response(JSON.stringify({
          ok: true,
          message: `Vol ${nextVol}`,
          room: {
            ok: true,
            audio: { ok: true, power: 'ON', volumeAbs: nextVol, volumeDb: nextVol - 80, volumeMaxAbs: 80, activePreset: 'treadmill' },
            lights: [],
            fans: [],
            displays: { hdmiOut: '1', mainTv: { label: 'Main TV', available: true }, spinTv: { label: 'Spin TV', available: false }, wallboard: { label: 'Wallboard', available: true } },
          },
        }), { status: 200 }));
      }
      return Promise.resolve(new Response(JSON.stringify({ ok: true }), { status: 200 }));
    });

    const r1 = await roomStore.send({ domain: 'audio', action: 'volume_step', delta: -3 });
    expect(r1.ok).toBe(true);
    expect(roomStore.state?.audio.volumeAbs).toBe(52);
    expect(sentPayloads[0]).toEqual({ domain: 'audio', action: 'volume_step', delta: -3 });
    fetchMock.mockRestore();
  });

  it('sends Hisense Main TV input selector actions (tv_hdmi1, tv_hdmi2, tv_home) and updates mainTv.input', async () => {
    const sentPayloads: unknown[] = [];
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((_input, init) => {
      const body = JSON.parse(String(init?.body || '{}'));
      sentPayloads.push(body);
      const nextInput = body.action === 'tv_hdmi1' ? 'hdmi1' : body.action === 'tv_hdmi2' ? 'hdmi2' : 'home';
      return Promise.resolve(new Response(JSON.stringify({
        ok: true,
        message: `Hisense: ${nextInput}`,
        room: {
          ok: true,
          audio: { ok: true, power: 'ON', volumeAbs: 58, volumeDb: -22, volumeMaxAbs: 80, activePreset: 'music_5ch' },
          lights: [],
          fans: [],
          displays: {
            hdmiOut: '1',
            mainTv: { label: 'Hisense', available: true, input: nextInput },
            spinTv: { label: 'Spin TV', available: true },
            wallboard: { label: 'Wallboard', available: true },
          },
        },
      }), { status: 200 }));
    });

    for (const [action, expected] of [
      ['tv_hdmi1', 'hdmi1'],
      ['tv_hdmi2', 'hdmi2'],
      ['tv_home', 'home'],
    ] as const) {
      const res = await roomStore.send({ domain: 'displays', action });
      expect(res.ok).toBe(true);
      expect(roomStore.state?.displays.mainTv.input).toBe(expected);
    }
    expect(sentPayloads).toEqual([
      { domain: 'displays', action: 'tv_hdmi1' },
      { domain: 'displays', action: 'tv_hdmi2' },
      { domain: 'displays', action: 'tv_home' },
    ]);
    fetchMock.mockRestore();
  });

  it('sends wallboard_reload and music control actions and syncs music state', async () => {
    const sentPayloads: unknown[] = [];
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((_input, init) => {
      const body = JSON.parse(String(init?.body || '{}'));
      sentPayloads.push(body);
      const isLiked = body.action === 'like' ? true : body.action === 'dislike' ? false : false;
      const isPaused = body.action === 'toggle';
      return Promise.resolve(new Response(JSON.stringify({
        ok: true,
        message: `${body.domain}:${body.action}`,
        room: {
          ok: true,
          audio: { ok: true, power: 'ON', volumeAbs: 60, volumeDb: -20, volumeMaxAbs: 80, activePreset: 'music_5ch' },
          lights: [],
          fans: [],
          displays: {
            hdmiOut: '1',
            mainTv: { label: 'Hisense', available: true, input: 'hdmi2' },
            spinTv: { label: 'Spin TV', available: true },
            wallboard: { label: 'Wallboard', available: true },
          },
          music: {
            available: true,
            target: 'cube',
            online: true,
            title: body.action === 'quick_mix' ? 'Surprise Anthem' : 'Thunderstruck',
            artist: 'AC/DC',
            videoId: 'v2AC41dglnM',
            isPaused,
            liked: isLiked,
          },
        },
      }), { status: 200 }));
    });

    const wbRes = await roomStore.send({ domain: 'displays', action: 'wallboard_reload' });
    expect(wbRes.ok).toBe(true);

    const toggleRes = await roomStore.send({ domain: 'music', action: 'toggle' });
    expect(toggleRes.ok).toBe(true);
    expect(roomStore.state?.music?.isPaused).toBe(true);
    expect(roomStore.state?.music?.title).toBe('Thunderstruck');

    await roomStore.send({ domain: 'music', action: 'previous' });
    await roomStore.send({ domain: 'music', action: 'next' });

    const mixRes = await roomStore.send({ domain: 'music', action: 'quick_mix', mixId: 'surprise' });
    expect(mixRes.ok).toBe(true);
    expect(roomStore.state?.music?.title).toBe('Surprise Anthem');

    const likeRes = await roomStore.send({ domain: 'music', action: 'like' });
    expect(likeRes.ok).toBe(true);
    expect(roomStore.state?.music?.liked).toBe(true);

    const dislikeRes = await roomStore.send({ domain: 'music', action: 'dislike' });
    expect(dislikeRes.ok).toBe(true);
    expect(roomStore.state?.music?.liked).toBe(false);

    expect(sentPayloads).toEqual([
      { domain: 'displays', action: 'wallboard_reload' },
      { domain: 'music', action: 'toggle' },
      { domain: 'music', action: 'previous' },
      { domain: 'music', action: 'next' },
      { domain: 'music', action: 'quick_mix', mixId: 'surprise' },
      { domain: 'music', action: 'like' },
      { domain: 'music', action: 'dislike' },
    ]);
    fetchMock.mockRestore();
  });

  it('resolves master 2-fan slots (greyed out when unpaired, live-bound when paired), modality ordering, and gym active state', async () => {
    expect(displaysFirstForModality('treadmill')).toBe(true);
    expect(displaysFirstForModality('ruck')).toBe(true);
    expect(displaysFirstForModality('spin')).toBe(true);
    expect(displaysFirstForModality('home')).toBe(true);
    expect(displaysFirstForModality('strength')).toBe(false);
    expect(displaysFirstForModality('airbike')).toBe(false);

    expect(isDisplayOn('PowerOn')).toBe(true);
    expect(isDisplayOn('PowerOff')).toBe(false);
    expect(isDisplayOn('on')).toBe(true);
    expect(isDisplayOn('off')).toBe(false);
    expect(isDisplayOn('')).toBeNull();

    const emptyFans = resolveGymFanSlots([]);
    expect(emptyFans.slots.map((s) => [s.slot, s.paired, s.label])).toEqual([
      ['tread', false, 'Tread Fan'],
      ['bike', false, 'Spin / Air Fan'],
    ]);
    expect(emptyFans.extra).toEqual([]);

    const mixedFans = resolveGymFanSlots([
      { id: 'armory_treadmill_fan', label: 'Treadmill Fan', type: 'toggle', on: true, available: true },
      { id: 'armory_floor_fan', label: 'Floor Fan', type: 'levels', on: false, available: true, levels: ['Off', 'High'] },
    ]);
    expect(mixedFans.slots[0]).toMatchObject({ slot: 'tread', id: 'armory_treadmill_fan', paired: true, on: true });
    expect(mixedFans.slots[1]).toMatchObject({ slot: 'bike', paired: false, label: 'Spin / Air Fan' });
    expect(mixedFans.extra.map((f) => f.id)).toEqual(['armory_floor_fan']);

    expect(isGymActive({
      ok: true,
      audio: { ok: true, power: 'STANDBY' },
      lights: [{ id: 'armory_lights', label: 'Gym Lights', type: 'toggle', on: false, available: true }],
      fans: [],
      displays: {
        hdmiOut: '1',
        mainTv: { label: 'Hisense', available: true, power: 'off' },
        spinTv: { label: 'Spin TV', available: true, power: 'PowerOff' },
        wallboard: { label: 'Wallboard', available: true, power: 'off' },
      },
    })).toBe(false);

    expect(isGymActive({
      ok: true,
      audio: { ok: true, power: 'STANDBY' },
      lights: [{ id: 'armory_lights', label: 'Gym Lights', type: 'toggle', on: false, available: true }],
      fans: [],
      displays: {
        hdmiOut: '1',
        mainTv: { label: 'Hisense', available: true, power: 'off' },
        spinTv: { label: 'Spin TV', available: true, power: 'PowerOn' },
        wallboard: { label: 'Wallboard', available: true, power: 'off' },
      },
    })).toBe(true);

    const sent: unknown[] = [];
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((_input, init) => {
      sent.push(JSON.parse(String(init?.body || '{}')));
      return Promise.resolve(new Response(JSON.stringify({ ok: true, message: 'Gym closed' }), { status: 200 }));
    });
    const res = await roomStore.send({ domain: 'gym', action: 'close' });
    expect(res.ok).toBe(true);
    expect(sent).toEqual([{ domain: 'gym', action: 'close' }]);
    fetchMock.mockRestore();
  });

  it('keeps Room More/Back layout locked with zero height shift and consistent On/Off display labels on Phone and Wallboard', () => {
    const root = resolve(process.cwd());
    const sheetTs = readFileSync(resolve(root, 'src/ui/roomSheet.ts'), 'utf8');
    const styleCss = readFileSync(resolve(root, 'src/style.css'), 'utf8');
    const wbTs = readFileSync(resolve(root, 'src/wallboard/page.ts'), 'utf8');

    // Zero-shift grid-area: 1 / 1 stage on both Phone and Wallboard
    expect(sheetTs).toContain('class="rm-stage"');
    expect(sheetTs).toContain('id="rmMainView" class="rm-stack rm-pane"');
    expect(sheetTs).toContain('id="rmAdvView" class="rm-stack rm-pane rm-pane-hidden"');
    expect(sheetTs).not.toContain("q('rmMainView').hidden");
    expect(styleCss).toContain('.rm-stage { display: grid; }');
    expect(styleCss).toContain('grid-area: 1 / 1;');

    expect(wbTs).toContain('class="wb-rm-stage"');
    expect(wbTs).toContain('id="wbRmMain" class="wb-rm-grid wb-rm-pane"');
    expect(wbTs).toContain('id="wbRmAdv" class="wb-rm-col wb-rm-pane wb-rm-hidden"');
    expect(wbTs).not.toContain('rmMain.hidden = rmAdvOpen');
    expect(wbTs).toContain('.wb-rm-stage { display:grid; }');
    expect(wbTs).toContain('grid-area:1 / 1;');

    // Consistent On/Off labels across Hisense, Spin TV, and Wallboard (no Sleep label)
    expect(sheetTs).toContain('data-disp="wallboard_on">On</button>');
    expect(sheetTs).toContain('data-disp="wallboard_off">Off</button>');
    expect(sheetTs).not.toContain('data-disp="wallboard_off">Sleep</button>');

    expect(wbTs).toContain('data-wbrm-disp="wallboard_on">On</button>');
    expect(wbTs).toContain('data-wbrm-disp="wallboard_off">Off</button>');
    expect(wbTs).not.toContain('data-wbrm-disp="wallboard_off">Sleep</button>');

    // Music page link directly on the Music card header across Phone and Wallboard
    expect(sheetTs).toContain('id="rmMusicPageLnk" href="${esc(musicUrl)}"');
    expect(sheetTs).toContain('>Music ↗</a>');
    expect(wbTs).toContain('id="wbRmMusicLink" href="/music"');
    expect(wbTs).toContain('window.__armoryOpenMusic = openMusic;');
  });

  it('holds Room pill across a single transient 503/network blip and auto-recovers when OptiPlex returns', async () => {
    const okState = {
      ok: true,
      audio: { ok: true, power: 'ON', volumeAbs: 54, volumeDb: -26, volumeMaxAbs: 80, activePreset: 'music_5ch' },
      lights: [{ id: 'armory_lights', label: 'Gym Lights', type: 'toggle', on: true, available: true }],
      fans: [{ id: 'tread_fan', label: 'Tread Fan', type: 'toggle', on: false, available: true }],
      displays: {
        hdmiOut: '1',
        mainTv: { label: 'Hisense', available: true, power: 'on' },
        spinTv: { label: 'Spin TV', available: true, power: 'PowerOff' },
        wallboard: { label: 'Wallboard', available: true, power: 'on' },
      },
    };

    let mode: 'ok' | '503' | 'net_err' = 'ok';
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.includes('/api/ping')) {
        if (mode === 'ok') {
          return Promise.resolve(new Response(JSON.stringify({ service: 'armory-cam', cameras: ['Rack Cam'] }), { status: 200 }));
        }
        return Promise.reject(new Error('Connection refused'));
      }
      if (mode === '503') {
        return Promise.resolve(new Response(JSON.stringify({ ok: false, error: 'hub restarting' }), { status: 503 }));
      }
      if (mode === 'net_err') {
        return Promise.reject(new Error('Failed to fetch'));
      }
      return Promise.resolve(new Response(JSON.stringify(okState), { status: 200 }));
    });

    // 1. Online baseline
    await roomStore.refresh(true);
    expect(roomStore.online).toBe(true);
    expect(isRoomAvailable('home')).toBe(true);

    // 2. Single transient network drop within grace window keeps Room pill available while retrying
    mode = 'net_err';
    await roomStore.refresh(true);
    expect(roomStore.online).toBe(true);
    expect(roomStore.error).toContain('Reconnecting');
    expect(isRoomAvailable('home')).toBe(true);

    // 3. Second consecutive network drop marks Room offline cleanly
    await roomStore.refresh(true);
    expect(roomStore.online).toBe(false);
    expect(isRoomAvailable('home')).toBe(false);

    // 4. Server comes back -> probeAndRecover() restores both gymCam + roomStore automatically
    mode = 'ok';
    const recovered = await roomStore.probeAndRecover();
    expect(recovered).toBe(true);
    expect(gymCam.online).toBe(true);
    expect(roomStore.online).toBe(true);
    expect(roomStore.error).toBe('');
    expect(isRoomAvailable('home')).toBe(true);

    // 5. Transient 503 keeps Room pill visible while flagging reconnect state
    mode = '503';
    await roomStore.refresh(true);
    expect(roomStore.online).toBe(true);
    expect(roomStore.error).toContain('hub restarting');

    fetchMock.mockRestore();
  });
});
