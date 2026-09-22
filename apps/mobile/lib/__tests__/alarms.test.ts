/**
 * Which reminders the phone should ring for.
 *
 * The rest of `alarms` is talking to Android; this is the part with a
 * decision in it, and the decision is worth pinning because getting it wrong
 * is silent in both directions — an alarm that never fires looks identical to
 * one nobody set, and an alarm for a cancelled reminder goes off at eleven
 * with no way to trace where it came from.
 */

import { dueForAlarm } from '../alarms';
import type { Reminder } from '../reminders';

const NOW = Date.parse('2026-09-22T12:00:00Z');

function reminder(overrides: Partial<Reminder> & { id: string }): Reminder {
  return {
    id: overrides.id,
    title: 'A meeting with Rahul',
    due_at: new Date(NOW + 60 * 60 * 1000).toISOString(),
    due_label: 'Today at 5:30 PM',
    status: 'pending',
    timezone: 'Asia/Kolkata',
    language: 'en-IN',
    source: 'text',
    snoozed: false,
    fire_count: 0,
    completed_at: null,
    last_fired_at: null,
    recurrence: null,
    created_at: new Date(NOW).toISOString(),
    ...overrides,
  } as Reminder;
}

describe('dueForAlarm', () => {
  it('rings for a pending reminder in the future', () => {
    const result = dueForAlarm([reminder({ id: 'r1' })], NOW);

    expect(result.map((r) => r.id)).toEqual(['r1']);
  });

  it.each(['completed', 'cancelled', 'paused'] as const)(
    'does not ring for a %s reminder',
    (status) => {
      const result = dueForAlarm([reminder({ id: 'r1', status })], NOW);

      expect(result).toEqual([]);
    },
  );

  it('does not ring for a time that has already passed', () => {
    // Came due while the app was closed. That is history, and firing it now
    // would be an alarm for a moment nobody can act on.
    const past = reminder({
      id: 'r1',
      due_at: new Date(NOW - 60 * 1000).toISOString(),
    });

    expect(dueForAlarm([past], NOW)).toEqual([]);
  });

  it('treats the current instant as past rather than future', () => {
    const exactly = reminder({ id: 'r1', due_at: new Date(NOW).toISOString() });

    expect(dueForAlarm([exactly], NOW)).toEqual([]);
  });

  it('keeps only the ones that qualify, out of a mixed list', () => {
    const result = dueForAlarm(
      [
        reminder({ id: 'future' }),
        reminder({ id: 'done', status: 'completed' }),
        reminder({ id: 'past', due_at: new Date(NOW - 1000).toISOString() }),
        reminder({ id: 'paused', status: 'paused' }),
        reminder({ id: 'later', due_at: new Date(NOW + 86_400_000).toISOString() }),
      ],
      NOW,
    );

    expect(result.map((r) => r.id)).toEqual(['future', 'later']);
  });

  it('is empty for an empty list rather than throwing', () => {
    expect(dueForAlarm([], NOW)).toEqual([]);
  });
});
