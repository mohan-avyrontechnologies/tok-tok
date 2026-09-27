/**
 * Which reminder belongs in which category.
 *
 * Pure, so it is tested directly rather than through a screen. The rules
 * look obvious written down and are the kind that rot quietly: a completed
 * promise that keeps appearing under Promises is not an error anybody
 * reports, it is just a list that slowly stops being trustworthy.
 *
 * The three time buckets are deliberately *not* recomputed here. They come
 * from the server, because "today" is a fact about the reader's timezone —
 * these tests assert that they are passed through untouched, which is the
 * property that would break if somebody decided to be clever locally.
 */

import { CATEGORIES, select, type Category } from '../note-categories';
import type { Reminder } from '../reminders';

function reminder(overrides: Partial<Reminder> & { id: string }): Reminder {
  return {
    title: 'Call Abhilash',
    due_at: '2026-09-27T05:30:00Z',
    timezone: 'Asia/Kolkata',
    status: 'pending',
    type: 'personal',
    recurrence: null,
    due_label: 'Today · 11:00 AM',
    snoozed: false,
    last_fired_at: null,
    fire_count: 0,
    completed_at: null,
    source: 'text',
    language: null,
    created_at: '2026-09-27T04:00:00Z',
    ...overrides,
  } as Reminder;
}

const EVERY_DAY = {
  freq: 'daily',
  interval: 1,
  by_weekday: [],
  by_monthday: null,
  hour: 9,
  minute: 0,
  label: 'Every day at 9:00 AM',
};

describe('the time buckets', () => {
  it('pass through exactly what the server decided', () => {
    const today = [reminder({ id: 'a' })];
    const overdue = [reminder({ id: 'b' })];
    const upcoming = [reminder({ id: 'c' })];
    const buckets = { today, overdue, upcoming, all: [] as Reminder[] };

    // Not recomputed from due_at: the server knows the timezone and this
    // does not.
    expect(select('today', buckets)).toBe(today);
    expect(select('overdue', buckets)).toBe(overdue);
    expect(select('upcoming', buckets)).toBe(upcoming);
  });
});

describe('the derived categories', () => {
  const all = [
    reminder({ id: 'personal' }),
    reminder({ id: 'follow-up', type: 'follow_up' }),
    reminder({ id: 'promise', type: 'promise' }),
    reminder({ id: 'repeating', recurrence: EVERY_DAY as never }),
    reminder({ id: 'done', status: 'completed', completed_at: '2026-09-27T06:00:00Z' }),
    reminder({ id: 'done-promise', type: 'promise', status: 'completed' }),
    reminder({ id: 'done-repeating', status: 'completed', recurrence: EVERY_DAY as never }),
  ];
  const buckets = { today: [], overdue: [], upcoming: [], all };

  const idsOf = (category: Category) => select(category, buckets).map((r) => r.id);

  it('follow-ups are the ones somebody is waiting on', () => {
    expect(idsOf('follow_ups')).toEqual(['follow-up']);
  });

  it('promises are the ones somebody committed to', () => {
    expect(idsOf('promises')).toEqual(['promise']);
  });

  it('recurring is decided by the repeat rule, not the type', () => {
    // `type === 'recurring'` exists in the schema and nothing writes it.
    // `recurrence` is what the scheduler reads, so it is what counts here.
    expect(idsOf('recurring')).toEqual(['repeating']);
  });

  it('completed holds everything finished, whatever kind it was', () => {
    expect(idsOf('completed')).toEqual(['done', 'done-promise', 'done-repeating']);
  });

  it('a finished item leaves its own category', () => {
    // The rot this guards: a promise kept forever listed as outstanding is
    // not an error anybody reports, it is a list that stops being read.
    expect(idsOf('promises')).not.toContain('done-promise');
    expect(idsOf('recurring')).not.toContain('done-repeating');
  });

  it('every category is selectable and returns an array', () => {
    for (const { key } of CATEGORIES) {
      expect(Array.isArray(select(key, buckets))).toBe(true);
    }
  });
});

describe('the vocabulary', () => {
  it('is the seven the product promises, in a deliberate order', () => {
    expect(CATEGORIES.map((c) => c.key)).toEqual([
      'today',
      'overdue',
      'upcoming',
      'follow_ups',
      'promises',
      'recurring',
      'completed',
    ]);
  });

  it('every category says what would fill it when empty', () => {
    // An empty list with no explanation reads as broken rather than new.
    for (const category of CATEGORIES) {
      expect(category.empty.trim().length).toBeGreaterThan(0);
    }
  });
});
