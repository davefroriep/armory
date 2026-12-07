import { describe, expect, it } from 'vitest';
import { TrackAccumulator, fmtMiles, fmtPace, haversineM, paceSecPerMile, type GpsFix } from '../src/domain/gps';
import {
  fitMapViewport,
  latLonToWorldPx,
  projectLatLonToViewport,
  projectRoute,
  routeFromSamples,
  routeStrokesFromSamples,
  visibleTileRange,
} from '../src/domain/route';
import { buildTcx } from '../src/domain/tcx';
import { Recorder } from '../src/workout/recorder';

// ~0.001 deg lat = 111.2 m
const fix = (n: number, secs: number, acc = 5): GpsFix => ({ lat: 40 + n * 0.001, lon: -74, alt: 10, acc, ms: 1_000_000 + secs * 1000 });

describe('gps track accumulation', () => {
  it('haversine ≈ 111 m per millidegree of latitude', () => {
    expect(haversineM({ lat: 40, lon: -74 }, { lat: 40.001, lon: -74 })).toBeGreaterThan(110);
    expect(haversineM({ lat: 40, lon: -74 }, { lat: 40.001, lon: -74 })).toBeLessThan(112.5);
  });

  it('accumulates distance only while active and ignores the walk-to-trailhead', () => {
    const t = new TrackAccumulator();
    t.ingest(fix(0, 0));
    t.ingest(fix(1, 80)); // not active yet -> no distance
    expect(t.distM).toBe(0);
    t.active = true;
    t.ingest(fix(2, 160));
    t.ingest(fix(3, 240));
    expect(t.distM).toBeGreaterThan(215);
    expect(t.distM).toBeLessThan(225);
  });

  it('drops bad accuracy, jitter and teleports', () => {
    const t = new TrackAccumulator();
    t.active = true;
    t.ingest(fix(0, 0));
    expect(t.ingest(fix(1, 60, 80))).toBe(false); // poor accuracy
    t.ingest({ ...fix(0, 10), lat: 40.00001 }); // ~1 m wobble
    expect(t.distM).toBe(0);
    expect(t.ingest(fix(50, 20))).toBe(false); // 5.5 km in 20 s
    expect(t.distM).toBe(0);
  });

  it('resume seeds prior distance; pace and formatting', () => {
    const t = new TrackAccumulator();
    t.seed(1609.344);
    expect(fmtMiles(t.distM)).toBe('1.00');
    expect(paceSecPerMile(1200, 1609.344)).toBeCloseTo(1200, 3);
    expect(fmtPace(1200)).toBe('20:00');
    expect(fmtPace(null)).toBe('--:--');
    expect(paceSecPerMile(60, 10)).toBeNull();
  });
});

describe('route + tcx + recorder', () => {
  it('thins long routes and projects with aspect preserved', () => {
    const samples = Array.from({ length: 1000 }, (_, i) => ({ t: i, w: 0, cad: 0, hr: 100, dist: i, kcal: 0, tr: 0, lat: 40 + i * 1e-5, lon: -74 + i * 1e-5 }));
    const r = routeFromSamples(samples, 100);
    expect(r.length).toBe(100);
    expect(r[0]).toEqual([40, -74]);
    const p = projectRoute(r, 320, 200, 18)!;
    expect(p.pts.every(([x, y]) => x >= 17 && x <= 303 && y >= 17 && y <= 183)).toBe(true);
    expect(projectRoute([[40, -74]], 320, 200, 18)).toBeNull();
  });

  it('TCX carries Position / Distance for GPS ruck trackpoints', () => {
    const xml = buildTcx({
      startEpochMs: 0, seconds: 2, kj: 0, kcal: 10, kind: 'hr',
      samples: [
        { t: 0, w: 0, cad: 0, hr: 120, dist: 0, lat: 40, lon: -74, alt: 12 },
        { t: 1, w: 0, cad: 0, hr: 121, dist: 1.4, lat: 40.00001, lon: -74, alt: 12.5 },
      ],
    }, 'Ruck');
    expect(xml).toContain('<LatitudeDegrees>40.000010</LatitudeDegrees>');
    expect(xml).toContain('<DistanceMeters>1.4</DistanceMeters>');
    expect(xml).toContain('<AltitudeMeters>12.5</AltitudeMeters>');
  });

  it('Recorder writes lat/lon + GPS distance into 1 Hz samples and finalizes distanceM', () => {
    const rec = new Recorder('r1', 'strength', 'ruck', 'Ruck', null, 180, undefined, null, false);
    const t = new TrackAccumulator();
    t.active = true;
    t.ingest({ lat: 40, lon: -74, alt: 5, acc: 5, ms: Date.now() });
    rec.gpsSource = (now) => t.sample(now);
    rec.tick(0, 0);
    t.ingest({ lat: 40.001, lon: -74, alt: 6, acc: 5, ms: Date.now() + 90_000 });
    rec.tick(1, 0, Date.now() + 90_000);
    expect(rec.samples[1].lat).toBeCloseTo(40.001, 5);
    expect(rec.samples[1].dist).toBeGreaterThan(100);
    expect(rec.finalize().distanceM).toBeGreaterThan(100);
  });
});

describe('multi-stroke GPS art & Web Mercator viewport', () => {
  it('keeps continuous tracks as 1 stroke and splits at >45m pause gaps with HR preserved', () => {
    const continuous = Array.from({ length: 10 }, (_, i) => ({
      t: i,
      w: 0,
      cad: 0,
      hr: 120 + i,
      dist: i * 1.4,
      kcal: 0,
      tr: 0,
      lat: 40.347 + i * 0.00002,
      lon: -74.064,
    }));
    const s1 = routeStrokesFromSamples(continuous, 50);
    expect(s1).toHaveLength(1);
    expect(s1[0].pts).toHaveLength(10);

    // Pause and jump ~111 m north for second letter
    const secondLetter = Array.from({ length: 10 }, (_, i) => ({
      t: 40 + i,
      w: 0,
      cad: 0,
      hr: 140 + i,
      dist: 14 + i * 1.4,
      kcal: 0,
      tr: 0,
      lat: 40.349 + i * 0.00002,
      lon: -74.063,
    }));
    const split = routeStrokesFromSamples([...continuous, ...secondLetter], 12);
    expect(split).toHaveLength(2);
    expect(split[0].hrs[0]).toBe(120);
    expect(split[0].hrs[split[0].hrs.length - 1]).toBe(129);
    expect(split[1].hrs[0]).toBe(140);
    expect(split[1].hrs[split[1].hrs.length - 1]).toBe(149);
    expect(split[0].pts.length + split[1].pts.length).toBeLessThanOrEqual(12);
  });

  it('fits Web Mercator viewport inside safe map bounds and covers full canvas with tiles', () => {
    const pts: [number, number][] = [
      [40.342, -74.072],
      [40.352, -74.058],
      [40.348, -74.065],
    ];
    const [wx, wy] = latLonToWorldPx(40.347, -74.064, 0);
    expect(wx).toBeGreaterThan(0);
    expect(wx).toBeLessThan(256);
    expect(wy).toBeGreaterThan(0);
    expect(wy).toBeLessThan(256);

    const vp = fitMapViewport(pts, {
      width: 1080,
      height: 1350,
      safeTop: 398,
      safeBottom: 414,
      safeX: 84,
      maxTileZoom: 16,
    })!;
    expect(vp).not.toBeNull();
    expect(vp.tileZoom).toBeLessThanOrEqual(16);

    for (const [lat, lon] of pts) {
      const [px, py] = projectLatLonToViewport(lat, lon, vp);
      expect(px).toBeGreaterThanOrEqual(83.9);
      expect(px).toBeLessThanOrEqual(1080 - 83.9);
      expect(py).toBeGreaterThanOrEqual(397.9);
      expect(py).toBeLessThanOrEqual(1350 - 413.9);
    }

    const range = visibleTileRange(vp);
    const leftEdge = range.minX * range.tilePx + range.offsetX;
    const rightEdge = (range.maxX + 1) * range.tilePx + range.offsetX;
    const topEdge = range.minY * range.tilePx + range.offsetY;
    const botEdge = (range.maxY + 1) * range.tilePx + range.offsetY;
    expect(leftEdge).toBeLessThanOrEqual(0);
    expect(rightEdge).toBeGreaterThanOrEqual(1080);
    expect(topEdge).toBeLessThanOrEqual(0);
    expect(botEdge).toBeGreaterThanOrEqual(1350);
  });
});
