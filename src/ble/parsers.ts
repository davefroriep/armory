/** Pure parsers for the BLE payloads (unit-tested). */

/** Parsed standard BLE Heart Rate Measurement (0x2A37) packet including Sensor Contact bits. */
export interface HeartRatePacket {
  hr: number;
  /** True when the strap supports skin-contact detection (flags bit 2 = 0x04). */
  contactSupported: boolean;
  /** True when skin contact is detected (flags bit 1 = 0x02); always true if unsupported. */
  contactDetected: boolean;
  /** Number of 16-bit R-R interval samples attached in this notification (flags bit 4 = 0x10). */
  rrCount: number;
}

/** Parses full 0x2A37 Heart Rate Measurement payload (BPM, contact flags, and R-R interval count). */
export function parseHeartRatePacket(dv: DataView): HeartRatePacket {
  if (dv.byteLength < 2) {
    return { hr: 0, contactSupported: false, contactDetected: false, rrCount: 0 };
  }
  const flags = dv.getUint8(0);
  const is16Bit = (flags & 0x01) !== 0;
  const hr = is16Bit && dv.byteLength >= 3 ? dv.getUint16(1, true) : dv.getUint8(1);
  const contactSupported = (flags & 0x04) !== 0;
  const contactDetected = contactSupported ? (flags & 0x02) !== 0 : hr > 0;
  let off = is16Bit ? 3 : 2;
  if (flags & 0x08) off += 2; // Energy Expended uint16
  let rrCount = 0;
  if ((flags & 0x10) && dv.byteLength > off) {
    rrCount = Math.floor((dv.byteLength - off) / 2);
  }
  return { hr, contactSupported, contactDetected, rrCount };
}

/** Standard Heart Rate Measurement (0x2A37): flags bit0 selects uint16 vs uint8 BPM. */
export function parseHeartRate(dv: DataView): number {
  return parseHeartRatePacket(dv).hr;
}

/** Splits a notification stream into newline-terminated lines (NUS frames are `{...}\n`). */
export class LineBuffer {
  private buf = '';
  private dec = new TextDecoder();
  push(chunk: ArrayBuffer | Uint8Array): string[] {
    this.buf += this.dec.decode(chunk, { stream: true });
    const parts = this.buf.split('\n');
    this.buf = parts.pop() ?? '';
    return parts.map((p) => p.trim()).filter(Boolean);
  }
  reset(): void {
    this.buf = '';
  }
}

export interface BikeFrame {
  w: number;
  cad: number;
  dist: number;
  kcal: number;
  spd: number;
  fan?: number;
  rfan?: number;
  pls?: number;
  dt?: number;
  ratio?: number;
  dev?: 'airbike' | 'spin';
  lvl?: number;
  tlvl?: number;
  tgt_w?: number;
  mode?: number;
  pot?: number;
  pos?: number;
}

/** AirBike / SS2K Spin 5 Hz NUS frame: {"dev":"airbike"|"spin","w":127.0,"cad":44.0,...} */
export function parseBikeLine(line: string): BikeFrame | null {
  try {
    const o = JSON.parse(line);
    if (typeof o !== 'object' || o === null || typeof o.w !== 'number' || typeof o.cad !== 'number') return null;
    if (o.dev && o.dev !== 'airbike' && o.dev !== 'spin') return null;
    const isSpin = o.dev === 'spin';
    const out: BikeFrame = {
      w: o.w,
      cad: o.cad,
      dist: Number(o.dist) || 0,
      kcal: Number(o.kcal) || 0,
      // SS2K Spin uses `spd` for stepper motor speed in Hz (e.g. 1500/3000), not road speed in km/h.
      spd: isSpin ? 0 : (Number(o.spd) || 0),
      ...(typeof o.fan === 'number' ? { fan: o.fan } : {}),
      ...(typeof o.rfan === 'number' ? { rfan: o.rfan } : {}),
      ...(typeof o.pls === 'number' ? { pls: o.pls } : {}),
      ...(typeof o.dt === 'number' ? { dt: o.dt } : {}),
      ...(typeof o.ratio === 'number' ? { ratio: o.ratio } : {}),
    };
    if (isSpin) {
      out.dev = 'spin';
      if (typeof o.lvl === 'number') out.lvl = o.lvl;
      if (typeof o.tlvl === 'number') out.tlvl = o.tlvl;
      if (typeof o.tgt_w === 'number') out.tgt_w = o.tgt_w;
      if (typeof o.mode === 'number') out.mode = o.mode;
      if (typeof o.pot === 'number') out.pot = o.pot;
      if (typeof o.pos === 'number') out.pos = o.pos;
    }
    return out;
  } catch {
    return null;
  }
}

export interface FtmsTreadmillFrame {
  spdKmh: number;
  spdMph: number;
  inclinePct: number;
  rampDeg: number;
}

/** Standard BLE FTMS Treadmill Data (0x2ACD): speed (km/h * 100), incline (% * 10), ramp angle (deg * 10). */
export function parseFtmsTreadmill(dv: DataView): FtmsTreadmillFrame | null {
  if (dv.byteLength < 2) return null;
  const flags = dv.getUint16(0, true);
  let off = 2;
  let spdKmh = 0;
  if (!(flags & 0x0001)) {
    if (off + 2 > dv.byteLength) return null;
    spdKmh = dv.getUint16(off, true) / 100;
    off += 2;
  }
  if (flags & 0x0002) off += 2; // average speed
  if (flags & 0x0004) off += 3; // total distance (uint24)
  let inclinePct = 0;
  let rampDeg = 0;
  if (flags & 0x0008 && off + 4 <= dv.byteLength) {
    inclinePct = dv.getInt16(off, true) / 10;
    rampDeg = dv.getInt16(off + 2, true) / 10;
    off += 4;
  }
  return {
    spdKmh,
    spdMph: spdKmh / 1.609344,
    inclinePct,
    rampDeg,
  };
}

export interface RscFrame {
  spdMs: number;
  cadenceSpm: number;
}

/** Standard BLE Running Speed and Cadence Measurement (0x2A53): instant speed (m/s * 256) + cadence (spm). */
export function parseRscMeasurement(dv: DataView): RscFrame | null {
  if (dv.byteLength < 4) return null;
  const spdMs = dv.getUint16(1, true) / 256;
  const cadenceSpm = dv.getUint8(3);
  return { spdMs, cadenceSpm };
}
