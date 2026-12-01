import { describe, expect, it } from 'vitest';
import { TrackAccumulator, fmtMiles, fmtPace, haversineM, paceSecPerMile, type GpsFix } from '../src/domain/gps';
import { projectRoute, routeFromSamples } from '../src/domain/route';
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
