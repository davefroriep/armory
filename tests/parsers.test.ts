import { describe, expect, it } from 'vitest';
import { LineBuffer, parseBikeLine, parseFtmsTreadmill, parseHeartRate, parseRscMeasurement } from '../src/ble/parsers';
import { summarize } from '../src/workout/summary';

describe('BLE parsers', () => {
  it('Polar H10: uint8 and uint16 heart rate', () => {
    expect(parseHeartRate(new DataView(new Uint8Array([0x10, 142]).buffer))).toBe(142);
    expect(parseHeartRate(new DataView(new Uint8Array([0x11, 0x2c, 0x01]).buffer))).toBe(300);
  });
  it('NUS line buffer reassembles frames split across notifications', () => {
    const lb = new LineBuffer();
    const enc = (s: string) => new TextEncoder().encode(s);
    expect(lb.push(enc('{"dev":"airbike","w":12'))).toEqual([]);
    expect(lb.push(enc('7.0,"cad":44.0}\n{"dev":"ai'))).toEqual(['{"dev":"airbike","w":127.0,"cad":44.0}']);
    expect(lb.push(enc('rbike","w":1,"cad":2}\n'))).toEqual(['{"dev":"airbike","w":1,"cad":2}']);
  });
  it('AirBike frame', () => {
    const f = parseBikeLine('{"dev":"airbike","w":127.0,"cad":44.0,"fan":488.8,"spd":16.87,"dist":452.1,"kcal":15.42,"pls":1042}');
    expect(f).toEqual({ w: 127, cad: 44, fan: 488.8, dist: 452.1, kcal: 15.42, spd: 16.87, pls: 1042 });
    const full = parseBikeLine('{"dev":"airbike","w":200,"cad":52,"rfan":580,"dt":19500,"ratio":11.11}');
    expect(full).toEqual({ w: 200, cad: 52, rfan: 580, dist: 0, kcal: 0, spd: 0, dt: 19500, ratio: 11.11 });
    expect(parseBikeLine('garbage')).toBeNull();
    expect(parseBikeLine('{"dev":"treadmill","w":1,"cad":2}')).toBeNull();
    expect(parseBikeLine('{"foo":1}')).toBeNull();
  });
  it('Spin Bike (SS2K) frame', () => {
    const s = parseBikeLine('{"dev":"spin","w":132,"cad":85.2,"lvl":24.3,"tlvl":24,"tgt_w":130,"mode":1,"pot":1158,"pos":8600}');
    expect(s).toEqual({
      dev: 'spin', w: 132, cad: 85.2, dist: 0, kcal: 0, spd: 0,
      lvl: 24.3, tlvl: 24, tgt_w: 130, mode: 1, pot: 1158, pos: 8600,
    });
    const full = parseBikeLine(
      '{"dev":"spin","w":132,"pos":8600,"pot":1158,"v":0.93,"sg":100,"ma":750,"spd":3000,"run":0,"cad":85.2,"stall":0,"pls":28798,"mode":1,"tgt_w":130,"rehab":0,"wo":0,"auto":0,"ws":0,"wp":0,"rev":0.0,"wk":0.000,"mw":0,"ratio":4.557,"tlvl":24,"lvl":24.3,"ew":132}',
    );
    expect(full).toMatchObject({
      dev: 'spin', w: 132, cad: 85.2, spd: 0, pls: 28798, ratio: 4.557,
      lvl: 24.3, tlvl: 24, tgt_w: 130, mode: 1, pot: 1158, pos: 8600,
    });
  });
  it('Horizon T101 Pod FTMS Treadmill Data (0x2ACD) and RSC (0x2A53)', () => {
    const dv = new DataView(new ArrayBuffer(8));
    dv.setUint16(0, 0x0008, true); // flags: instant speed + incline/ramp present
    dv.setUint16(2, 480, true); // 4.80 km/h (~2.98 mph)
    dv.setInt16(4, 45, true); // 4.5% grade
    dv.setInt16(6, 26, true); // 2.6 deg ramp
    const f = parseFtmsTreadmill(dv)!;
    expect(f.spdKmh).toBeCloseTo(4.8, 2);
    expect(f.spdMph).toBeCloseTo(4.8 / 1.609344, 3);
    expect(f.inclinePct).toBeCloseTo(4.5, 1);
    expect(f.rampDeg).toBeCloseTo(2.6, 1);
    expect(parseFtmsTreadmill(new DataView(new ArrayBuffer(1)))).toBeNull();

    const rsc = new DataView(new ArrayBuffer(4));
    rsc.setUint8(0, 0x00);
    rsc.setUint16(1, 340, true); // 340 / 256 m/s
    rsc.setUint8(3, 172); // 172 spm
    const r = parseRscMeasurement(rsc)!;
    expect(r.spdMs).toBeCloseTo(340 / 256, 3);
    expect(r.cadenceSpm).toBe(172);
    expect(parseRscMeasurement(new DataView(new ArrayBuffer(3)))).toBeNull();
  });
});

describe('summarize', () => {
  it('computes kJ, averages and maxima, ignoring HR dropouts', () => {
    const s = summarize([
      { t: 0, w: 100, cad: 40, hr: 100, dist: 0, kcal: 0, tr: 0 },
      { t: 1, w: 300, cad: 60, hr: 0, dist: 1, kcal: 0, tr: 0 },
      { t: 2, w: 200, cad: 50, hr: 140, dist: 2, kcal: 0, tr: 0 },
    ]);
    expect(s.seconds).toBe(3);
    expect(s.kj).toBeCloseTo(0.6);
    expect(s.avgW).toBeCloseTo(200);
    expect(s.maxW).toBe(300);
    expect(s.avgHr).toBeCloseTo(120);
    expect(s.maxHr).toBe(140);
  });
});
