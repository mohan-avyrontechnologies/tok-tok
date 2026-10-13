/**
 * When the app locks itself, and the three ways that goes quietly wrong.
 *
 * None of this is reproducible by hand without waiting fifteen minutes, and
 * both failure directions are silent. Too eager and somebody is challenged
 * every time they glance at a notification; too slack and a phone left on a
 * desk shows a work conversation to whoever picks it up. Neither announces
 * itself, and the second one is only discovered by the person it happens
 * to.
 */

import {
  DEFAULT_SETTINGS,
  LOCK_DELAYS,
  NO_DEVICE_LOCK_MESSAGE,
  canLock,
  graceMs,
  lockDelayLabel,
  shouldLock,
  shouldHideFromRecents,
  type AppLockSettings,
  type LockDelay,
} from '../app-lock';

const NOW = 1_760_000_000_000;

function settings(over: Partial<AppLockSettings> = {}): AppLockSettings {
  return { ...DEFAULT_SETTINGS, enabled: true, ...over };
}

describe('when the feature is off', () => {
  it('never locks, however long the app was away', () => {
    const off = settings({ enabled: false });
    expect(shouldLock(off, NOW - 60 * 60_000, NOW)).toBe(false);
  });

  it('does not lock even with no record of leaving', () => {
    // The "no record" case locks when the feature is on. It must not leak
    // into the off state, or turning the lock off would strand somebody on
    // a lock screen after the next cold start.
    expect(shouldLock(settings({ enabled: false }), null, NOW)).toBe(false);
  });

  it('leaves the recents preview alone', () => {
    expect(shouldHideFromRecents(settings({ enabled: false }))).toBe(false);
  });
});

describe('with no grace period', () => {
  const immediate = settings({ delay: 'immediately' });

  it('locks the instant the app is backgrounded', () => {
    expect(shouldLock(immediate, NOW, NOW)).toBe(true);
  });

  it('locks after any time at all', () => {
    expect(shouldLock(immediate, NOW - 1, NOW)).toBe(true);
  });
});

describe('with a grace period', () => {
  it.each([
    ['1m', 60_000],
    ['5m', 5 * 60_000],
    ['15m', 15 * 60_000],
  ] as const)('%s waits the full period', (delay, ms) => {
    const config = settings({ delay });
    // One millisecond short: still open. This is the half that makes the
    // feature usable — taking a photo and coming back must not challenge
    // somebody who set a five-minute grace.
    expect(shouldLock(config, NOW - (ms - 1), NOW)).toBe(false);
    // Exactly the period: locked. The boundary belongs to the lock,
    // because "after 1 minute" read as "after more than 1 minute" is a
    // setting that does not do what it says.
    expect(shouldLock(config, NOW - ms, NOW)).toBe(true);
    expect(shouldLock(config, NOW - (ms + 1), NOW)).toBe(true);
  });

  it('does not confuse one period for another', () => {
    // Four minutes away: locked under a 1-minute rule, open under 5.
    const away = NOW - 4 * 60_000;
    expect(shouldLock(settings({ delay: '1m' }), away, NOW)).toBe(true);
    expect(shouldLock(settings({ delay: '5m' }), away, NOW)).toBe(false);
  });
});

describe('when there is no record of leaving', () => {
  it('locks', () => {
    /**
     * A cold start, or a process Android killed while it was away — which
     * it does constantly, and most readily to an app that has been in the
     * background a while. Exactly when the lock matters.
     *
     * Reading null as "no time has passed" would make force-quitting the
     * app a way past the lock: the easiest thing in the world to do by
     * accident, and the first thing anybody would try on purpose.
     */
    for (const delay of LOCK_DELAYS) {
      expect(shouldLock(settings({ delay }), null, NOW)).toBe(true);
    }
  });
});

describe('when the clock moves backwards', () => {
  it('locks rather than staying open for ever', () => {
    // A timezone change, an NTP correction, somebody setting the date by
    // hand. Read as a negative interval it would never reach the grace
    // period, and the app would stay unlocked indefinitely — a lock that
    // can be disabled by changing the clock is not a lock.
    expect(shouldLock(settings({ delay: '15m' }), NOW + 60_000, NOW)).toBe(true);
  });
});

describe('the recents preview', () => {
  it('is hidden whenever the lock is on, not only while it is engaged', () => {
    // The switcher snapshot is taken as the app leaves. A fifteen-minute
    // grace period protects nothing if the chat list is legible in the
    // switcher for those fifteen minutes.
    expect(shouldHideFromRecents(settings({ delay: '15m' }))).toBe(true);
  });
});

describe('what the device can do', () => {
  it('allows the lock with biometrics', () => {
    expect(canLock('biometric')).toBe(true);
  });

  it('allows the lock with only a PIN or pattern', () => {
    // The gap this exists for. A phone with a PIN and no fingerprint can
    // authenticate perfectly well, and refusing would deny the feature to
    // anybody who has not enrolled a fingerprint.
    expect(canLock('passcode')).toBe(true);
  });

  it('refuses when the phone has no screen lock at all', () => {
    expect(canLock('none')).toBe(false);
  });

  it('explains what to do rather than just failing', () => {
    // The toggle stays off and says why. Turning itself off a moment after
    // being switched on reads as a bug.
    expect(NO_DEVICE_LOCK_MESSAGE).toMatch(/no screen lock/i);
    expect(NO_DEVICE_LOCK_MESSAGE).toMatch(/PIN|pattern|password|fingerprint/i);
  });
});

describe('the settings themselves', () => {
  it('start switched off', () => {
    // A security feature that turns itself on is a support ticket. And a
    // fresh install has nothing in it worth locking yet.
    expect(DEFAULT_SETTINGS.enabled).toBe(false);
    expect(DEFAULT_SETTINGS.hideNotificationContent).toBe(false);
  });

  it('offer every delay with its own label', () => {
    const labels = LOCK_DELAYS.map(lockDelayLabel);
    expect(new Set(labels).size).toBe(LOCK_DELAYS.length);
    for (const label of labels) expect(label.length).toBeGreaterThan(0);
  });

  it('order the delays from strictest to loosest', () => {
    // The order the settings screen renders them in. Strictest first, so
    // the safest option is the one somebody lands on.
    const periods = LOCK_DELAYS.map(graceMs);
    expect(periods).toEqual([...periods].sort((a, b) => a - b));
    expect(periods[0]).toBe(0);
  });

  it.each(LOCK_DELAYS)('%s is a real duration', (delay: LockDelay) => {
    expect(graceMs(delay)).toBeGreaterThanOrEqual(0);
    expect(Number.isFinite(graceMs(delay))).toBe(true);
  });
});
