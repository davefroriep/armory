export interface TcxSample {
  /** Active seconds since workout start. */
  t: number;
  w: number;
  cad: number;
  hr: number;
  /** Cumulative metres. */
  dist: number;
  spd?: number;
  inc?: number;
  lat?: number;
  lon?: number;
  alt?: number;
}

export interface TcxInput {
  startEpochMs: number;
  seconds: number;
  /** Mechanical work in kJ. Exported as Calories (1 kJ = 1 kcal, matching Bowflex / Intervals). */
  kj: number;
  /** Energy in kcal when it is not mechanical work (strength: HR-based estimate). Overrides `kj`. */
  kcal?: number;
  samples: TcxSample[];
  /** 'bike' = power/cadence/distance; 'run' = treadmill speed/distance/run cadence; 'hr' = heart-rate-only session (strength). */
  kind?: 'bike' | 'run' | 'hr';
}

const esc = (s: string) => s.replace(/[<>&]/g, (c) => (c === '<' ? '&lt;' : c === '>' ? '&gt;' : '&amp;'));

export function buildTcx(input: TcxInput, name: string): string {
  const start = new Date(input.startEpochMs).toISOString();
  const hasGpsRun = input.kind === 'run' && input.samples.some((p) => p.lat !== undefined && p.lon !== undefined);
  const hasIndoorIncline = input.kind === 'run' && !hasGpsRun && input.samples.some((p) => (p.inc ?? 0) > 0);
  let virtAltM = 0;
  let prevDistM: number | null = null;
  const pts = input.samples
    .map((p) => {
      const time = new Date(input.startEpochMs + p.t * 1000).toISOString();
      const hr = p.hr > 30 ? `<HeartRateBpm><Value>${Math.round(p.hr)}</Value></HeartRateBpm>` : '';
      if (input.kind === 'hr') {
        if (p.lat === undefined || p.lon === undefined) return `<Trackpoint><Time>${time}</Time>${hr}</Trackpoint>`;
        const pos = `<Position><LatitudeDegrees>${p.lat.toFixed(6)}</LatitudeDegrees><LongitudeDegrees>${p.lon.toFixed(6)}</LongitudeDegrees></Position>`;
        const alt = p.alt !== undefined ? `<AltitudeMeters>${p.alt.toFixed(1)}</AltitudeMeters>` : '';
        return `<Trackpoint><Time>${time}</Time>${pos}${alt}<DistanceMeters>${p.dist.toFixed(1)}</DistanceMeters>${hr}</Trackpoint>`;
      }
      if (input.kind === 'run') {
        const spdMs = ((p.spd ?? 0) / 3.6).toFixed(3);
        const runCad = p.cad > 0 ? `<ns3:RunCadence>${Math.round(p.cad / 2)}</ns3:RunCadence>` : '';
        const pos = p.lat !== undefined && p.lon !== undefined
          ? `<Position><LatitudeDegrees>${p.lat.toFixed(6)}</LatitudeDegrees><LongitudeDegrees>${p.lon.toFixed(6)}</LongitudeDegrees></Position>`
          : '';
        let alt = '';
        if (p.lat !== undefined && p.lon !== undefined && p.alt !== undefined) {
          alt = `<AltitudeMeters>${p.alt.toFixed(1)}</AltitudeMeters>`;
        } else if (hasIndoorIncline) {
          if (prevDistM !== null) {
            const dDist = Math.max(0, p.dist - prevDistM);
            const incPct = Math.max(0, p.inc ?? 0);
            if (dDist > 0 && incPct > 0) virtAltM += dDist * (incPct / 100);
          }
          prevDistM = p.dist;
          alt = `<AltitudeMeters>${virtAltM.toFixed(1)}</AltitudeMeters>`;
        }
        return (
          `<Trackpoint><Time>${time}</Time>${pos}${alt}<DistanceMeters>${p.dist.toFixed(1)}</DistanceMeters>${hr}` +
          `<Extensions><ns3:TPX><ns3:Speed>${spdMs}</ns3:Speed>${runCad}</ns3:TPX></Extensions></Trackpoint>`
        );
      }
      return (
        `<Trackpoint><Time>${time}</Time><DistanceMeters>${p.dist.toFixed(1)}</DistanceMeters>${hr}` +
        `<Cadence>${Math.round(p.cad)}</Cadence>` +
        `<Extensions><ns3:TPX><ns3:Watts>${Math.round(p.w)}</ns3:Watts></ns3:TPX></Extensions></Trackpoint>`
      );
    })
    .join('');
  const dist = input.samples.length ? input.samples[input.samples.length - 1].dist : 0;
  const hasGps = input.kind === 'hr' && input.samples.some((p) => p.lat !== undefined);
  const sport = input.kind === 'hr' ? 'Other' : input.kind === 'run' ? 'Running' : 'Biking';
  return `<?xml version="1.0" encoding="UTF-8"?>
<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2" xmlns:ns3="http://www.garmin.com/xmlschemas/ActivityExtension/v2">
<Activities><Activity Sport="${sport}"><Id>${start}</Id><Notes>${esc(name)}</Notes>
<Lap StartTime="${start}"><TotalTimeSeconds>${input.seconds}</TotalTimeSeconds>${input.kind === 'hr' && !hasGps ? '' : `<DistanceMeters>${dist.toFixed(1)}</DistanceMeters>`}<Calories>${Math.round(input.kcal ?? input.kj)}</Calories><Intensity>Active</Intensity><TriggerMethod>Manual</TriggerMethod>
<Track>${pts}</Track></Lap></Activity></Activities>
</TrainingCenterDatabase>`;
}
