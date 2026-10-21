/**
 * Can a notification actually reach this person — graded, and testable.
 *
 * ## What these are really pinning
 *
 * Five investigations into "it was silent" began with a USB cable, and each
 * ended at one setting or one piece of state the app either knew or could
 * have known. The screen that shows them is only worth having if its
 * judgements are right, and two of those judgements are easy to get subtly
 * wrong in a way that makes the screen worse than nothing:
 *
 * **A green on a channel Android has muted.** A channel's settings freeze at
 * creation and cannot be raised by any amount of code, so the only honest
 * check compares what Android *holds* against what was asked for. A check
 * that read both sides from the same constant would pass whatever had been
 * done to it.
 *
 * **A green on something unreadable.** Battery optimisation and the
 * notification volume cannot be read from JavaScript in this build, and a
 * green beside a setting that is strangling the app is precisely how three
 * days went into the announcement bug. They are amber, and these tests say
 * so, so that a later "tidy-up" cannot quietly make them green.
 */
import {
  FILTER,
  TOKEN_STALE_AFTER_MS,
  describeAge,
  describeLastPush,
  gradeBackgroundLocation,
  gradeChannel,
  gradeDoNotDisturb,
  gradePermission,
  gradeToken,
  unreadableChecks,
  worstOf,
  type ChannelState,
} from '@/lib/notification-health';

const MESSAGES = { id: 'messages', label: 'Messages', importance: 4, audible: true };

function channel(over: Partial<ChannelState> = {}): ChannelState {
  return { id: 'messages', importance: 4, sound: 'default', bypassDnd: false, ...over };
}

describe('a channel as Android holds it', () => {
  it('is fine at the importance it was created with', () => {
    expect(gradeChannel(MESSAGES, channel()).verdict).toBe('ok');
  });

  it('is bad when Android has no sound for it', () => {
    // The failure that cannot be fixed in code: a channel's sound freezes at
    // creation, so an app sending to a muted channel succeeds every time and
    // is silent every time.
    const check = gradeChannel(MESSAGES, channel({ sound: null }));
    expect(check.verdict).toBe('bad');
    expect(check.detail).toContain('no sound');
    expect(check.fix).toBeDefined();
  });

  it('is bad when its importance has been lowered beneath it', () => {
    const check = gradeChannel(MESSAGES, channel({ importance: 2 }));
    expect(check.verdict).toBe('bad');
    // Says the thing that is not obvious: the app cannot put it back.
    expect(check.detail).toContain('cannot be raised');
  });

  it('is bad when the channel does not exist at all', () => {
    const check = gradeChannel(MESSAGES, undefined);
    expect(check.verdict).toBe('bad');
    expect(check.detail).toContain('does not exist');
  });

  it('does not complain about a channel meant to be silent', () => {
    // The announcement-silent and reminder-silent channels exist precisely
    // to make no sound. Grading them like the others would put a permanent
    // red on a screen whose whole value is that red means something.
    const silent = { id: 'quiet', label: 'Quiet', importance: 3, audible: false };
    expect(gradeChannel(silent, channel({ id: 'quiet', sound: null })).verdict).toBe('ok');
  });
});

describe('the permission', () => {
  it('is bad when not granted', () => {
    expect(gradePermission({ granted: false }).verdict).toBe('bad');
  });

  it('is bad when granted at an importance that makes no sound', () => {
    // Allowed and inaudible is the state nobody thinks to look for, because
    // the permission screen says "allowed".
    expect(gradePermission({ granted: true, importance: 2 }).verdict).toBe('bad');
  });

  it('is fine when granted at a normal importance', () => {
    expect(gradePermission({ granted: true, importance: 4 }).verdict).toBe('ok');
  });

  it('does not fail a phone that did not say', () => {
    // iOS has no importance. Absent is not low.
    expect(gradePermission({ granted: true }).verdict).toBe('ok');
  });
});

describe('Do Not Disturb', () => {
  it('is fine when off', () => {
    expect(gradeDoNotDisturb(FILTER.ALL).verdict).toBe('ok');
  });

  it.each([
    [FILTER.NONE, 'silencing everything'],
    [FILTER.ALARMS, 'alarms only'],
    [FILTER.PRIORITY, 'priority only'],
  ])('is bad when on (%i)', (filter, says) => {
    const check = gradeDoNotDisturb(filter);
    expect(check.verdict).toBe('bad');
    expect(check.detail.toLowerCase()).toContain(says);
  });

  it('is unknown rather than fine when the phone did not say', () => {
    expect(gradeDoNotDisturb(undefined).verdict).toBe('unknown');
  });
});

describe('background location', () => {
  it('needs all the time, not while-in-use', () => {
    // The fault that made place reminders unreachable for two days: a fence
    // that only runs while the app is open is not a fence.
    expect(gradeBackgroundLocation('always').verdict).toBe('ok');
    expect(gradeBackgroundLocation('whenInUse').verdict).toBe('bad');
    expect(gradeBackgroundLocation('denied').verdict).toBe('bad');
    expect(gradeBackgroundLocation('undetermined').verdict).toBe('bad');
  });

  it('says a place reminder cannot fire, not that permission is missing', () => {
    // The consequence rather than the mechanism: "a reminder can never fire"
    // is what somebody is looking for an explanation of.
    expect(gradeBackgroundLocation('whenInUse').detail).toContain('never fire');
  });
});

describe('the push token', () => {
  const now = 1_700_000_000_000;

  it('is bad when the phone has never registered', () => {
    expect(gradeToken({ registeredAt: null, now }).verdict).toBe('bad');
  });

  it('is fine when the server accepted it recently', () => {
    expect(gradeToken({ registeredAt: now - 60_000, now }).verdict).toBe('ok');
  });

  it('is bad when it has aged out', () => {
    // Firebase replaces tokens without warning — a restore, a reinstall, a
    // clear-data — and the server prunes what it rejects. An old acceptance
    // is the only visible sign.
    const check = gradeToken({ registeredAt: now - TOKEN_STALE_AFTER_MS - 1, now });
    expect(check.verdict).toBe('bad');
    expect(check.fix).toContain('register');
  });
});

describe('the last notification received', () => {
  it('is never red for a quiet day', () => {
    // A red here would cry wolf at everybody who simply was not messaged,
    // and a screen whose reds are routine is a screen nobody reads.
    expect(describeLastPush({ at: null, now: 1 }).verdict).toBe('unknown');
    expect(describeLastPush({ at: 0, now: 30 * 24 * 60 * 60 * 1000 }).verdict).toBe('ok');
  });
});

describe('what cannot be read from JavaScript', () => {
  it('is amber, never green', () => {
    // If this ever passes as 'ok', the screen has started lying about the
    // two settings most likely to be the actual cause.
    for (const check of unreadableChecks()) {
      expect(check.verdict).toBe('unknown');
      expect(check.fix).toBeDefined();
    }
  });

  it('names both of them', () => {
    const keys = unreadableChecks().map((check) => check.key);
    expect(keys).toContain('battery');
    expect(keys).toContain('volume');
  });

  it('explains the consequence rather than the API limit', () => {
    const battery = unreadableChecks().find((check) => check.key === 'battery');
    expect(battery?.detail).toContain('Unrestricted');
  });
});

describe('the overall verdict', () => {
  it('is the worst of them', () => {
    const ok = { key: 'a', label: 'a', verdict: 'ok' as const, detail: '' };
    const bad = { key: 'b', label: 'b', verdict: 'bad' as const, detail: '' };
    const unknown = { key: 'c', label: 'c', verdict: 'unknown' as const, detail: '' };

    expect(worstOf([ok, ok])).toBe('ok');
    expect(worstOf([ok, unknown])).toBe('unknown');
    expect(worstOf([ok, unknown, bad])).toBe('bad');
  });
});

describe('describeAge', () => {
  it('reads as a person would say it', () => {
    expect(describeAge(4_000)).toBe('4s');
    expect(describeAge(90_000)).toBe('2 min');
    expect(describeAge(3 * 60 * 60 * 1000)).toBe('3h');
    expect(describeAge(5 * 24 * 60 * 60 * 1000)).toBe('5 days');
  });
});
