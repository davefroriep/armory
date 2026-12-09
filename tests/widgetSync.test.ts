import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { PHASE1_PLAN, defaultQueueState } from '../src/domain/plan';
import { buildWidgetCalendarPayload } from '../src/native/widgetSync';
import type { Exercise, LiftSession } from '../src/lifts/types';

const stubEx = (id: string): Exercise => ({
  id,
  name: id,
  equip: 'bb',
  type: 'weight',
  primary: ['qu'],
  secondary: [],
});

describe('buildWidgetCalendarPayload', () => {
  it('generates 7 Sun–Sat weeks centered around today with concise titles and statuses', () => {
    const lift: LiftSession = {
      id: 'l-1',
      name: 'Lower 1',
      routineId: null,
      eventId: null,
      planSlot: '0:0',
      startMs: new Date('2026-11-23T08:00:00').getTime(),
      endMs: new Date('2026-11-23T08:50:00').getTime(),
      status: 'done',
      exs: [{
        uid: 'e1',
        exId: 'low-bar-squat',
        sets: [{ id: 's1', kind: 'n', w: 100, r: 5, done: true }],
      }],
      note: '',
      rpe: 7,
      bwKg: 88.5,
    };

    const payload = buildWidgetCalendarPayload({
      today: '2026-11-24',
      nowMs: 1_700_000_000_000,
      plan: PHASE1_PLAN,
      queue: {
        ...defaultQueueState(),
        stepIndex: 1,
        stagedDate: '2026-11-24',
        slotDates: { 1: '2026-11-25' },
      },
      restDay: 0,
      liftSessions: [lift],
      workoutsMeta: [],
      exOf: stubEx,
      unit: 'lb',
    });

    expect(payload.v).toBe(1);
    expect(payload.weeks).toHaveLength(7); // offsets -2..+4
    const curWeek = payload.weeks[2];
    expect(curWeek.sunYmd).toBe('2026-11-22');
    expect(curWeek.days).toHaveLength(7);
    expect(curWeek.days.map((d) => d.dow)).toEqual(['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT']);

    // Mon 23 done lift
    const mon = curWeek.days[1];
    expect(mon.kind).toBe('done');
    expect(mon.items[0].title).toBe('Lower 1');
    expect(mon.items[0].state).toBe('done');

    // Tue 24 today
    const tue = curWeek.days[2];
    expect(tue.kind).toBe('today');
    expect(tue.items[0].title).toBe('Upper 1');
    expect(tue.items[0].state).toBe('pending');

    // Wed 25 pushed Z5 slot -> marked moved
    const wed = curWeek.days[3];
    expect(wed.kind).toBe('upcoming');
    expect(wed.items.some((i) => i.modality === 'airbike' && i.state === 'moved')).toBe(true);

    // Day 6 (step 5 -> next training day across weeks) Ruck slot labels modality as 'Ruck', not 'Strength'
    const ruckItem = payload.weeks.flatMap((w) => w.days).flatMap((d) => d.items).find((i) => i.modality === 'ruck');
    expect(ruckItem).toBeTruthy();
    expect(ruckItem!.sub).toContain('Ruck ·');

    // Carry-over Strength extra on a cardio-only day sorts before planned AirBike in widget items
    const carryPayload = buildWidgetCalendarPayload({
      today: '2026-12-09',
      nowMs: 1_700_000_000_000,
      plan: PHASE1_PLAN,
      queue: {
        ...defaultQueueState(),
        stepIndex: 17,
        stagedDate: '2026-12-09',
        extras: [{
          id: 'u2-fin',
          name: 'Upper 2 (Finish)',
          date: '2026-12-09',
          equipment: 'strength',
          seconds: 2160,
          description: 'Carry-over',
        }],
      },
      restDay: 0,
      liftSessions: [],
      workoutsMeta: [],
      exOf: stubEx,
      unit: 'lb',
    });
    const wedItems = carryPayload.weeks[2].days[3].items;
    expect(wedItems.map((i) => i.modality)).toEqual(['strength', 'airbike']);
  });

  it('uses only @RemoteView-allowed tags in widget_armory_week.xml and includes all 7 day_bar IDs', () => {
    const allowedTags = new Set([
      'LinearLayout',
      'FrameLayout',
      'RelativeLayout',
      'GridLayout',
      'TextView',
      'ImageView',
      'ImageButton',
      'Button',
      'Chronometer',
      'ProgressBar',
      'AnalogClock',
      'ViewFlipper',
      'ListView',
      'GridView',
      'StackView',
      'AdapterViewFlipper',
      'ViewStub',
    ]);
    const xmlPath = resolve(process.cwd(), 'android/app/src/main/res/layout/widget_armory_week.xml');
    const xml = readFileSync(xmlPath, 'utf8');
    const tags = [...xml.matchAll(/<([A-Za-z_][A-Za-z0-9_.]*)\b/g)].map((m) => m[1]);
    expect(tags.length).toBeGreaterThan(0);
    for (const tag of tags) {
      expect(allowedTags.has(tag), `Disallowed RemoteViews tag <${tag}> in widget_armory_week.xml`).toBe(true);
    }
    for (let i = 0; i < 7; i++) {
      expect(xml).toContain(`android:id="@+id/day_bar_${i}"`);
    }
  });
});
