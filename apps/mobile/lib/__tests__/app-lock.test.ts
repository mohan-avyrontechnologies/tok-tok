/**
 * When the app locks itself, and the ways that goes quietly wrong.
 *
 * None of this is reproducible by hand without waiting five minutes, and
 * both failure directions are silent. Too eager and somebody is challenged
 * every time they glance at a notification; too slack and a phone left on a
 * desk shows a work conversation to whoever picks it up. Neither announces
 * itself, and the second one is only discovered by the person it happens to.
 *
 * The lock is mandatory now, so the "feature is off" cases are gone and the
 * interesting ones moved: what happens on a phone that *cannot* lock, and
 * what the gate shows while it does not yet know.
 */

import {
  MIN_GRACE_MS,
  DEFAULT_SETTINGS,
  LOCK_DELAYS,
  NO_DEVICE_LOCK_MESSAGE,
  canLock,
  gateState,
  graceMs,
  lockDelayLabel,
  migrateDelay,
  parseSettings,
  shouldLock,
  shouldHideFromRecents,
  type AppLockSettings,
  type GateInput,
  type LockDelay,
} from '../app-lock';

const NOW = 1_760_000_000_000;

function settings(over: Partial<AppLockSettings> = {}): AppLockSettings {
  return { ...DEFAULT_SETTINGS, ...over };
}

describe('with the shortest grace period', () => {
  const immediate = settings({ delay: 'immediately' });

  // These two asserted that "immediately" meant zero, and zero is what made
  // the app unusable on build 31: every system screen Tok-Tok opens for
  // itself — the microphone prompt, a picker, the camera — takes the app out
  // of `active` and brings it back a second later, and each of those round
  // trips locked it. Recording and uploading were impossible.
  //
  // So "immediately" now means `MIN_GRACE_MS`, and these say so rather than
  // being deleted: the behaviour they pinned was deliberate once, and the
  // record of it changing belongs next to the new expectation.

  it('does not lock on an instant round trip', () => {
    expect(shouldLock(immediate, NOW, NOW)).toBe(false);
  });

  it('does not lock inside the floor', () => {
    expect(shouldLock(immediate, NOW - (MIN_GRACE_MS - 1), NOW)).toBe(false);
  });

  it('locks once the floor has passed', () => {
    expect(shouldLock(immediate, NOW - (MIN_GRACE_MS + 1), NOW)).toBe(true);
  });

  it('is still the strictest option on offer', () => {
    // The floor is a backstop, not a change of meaning. Immediately must
    // still be the shortest of the three or the setting is a lie.
    expect(graceMs('immediately')).toBeLessThan(graceMs('1m'));
  });
});

describe('with a grace period', () => {
  it.each([
    ['1m', 60_000],
    ['5m', 5 * 60_000],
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
    expect(shouldLock(settings({ delay: '5m' }), NOW + 60_000, NOW)).toBe(true);
  });
});

describe('the recents preview', () => {
  it('is blanked whenever the phone can lock, not only while locked', () => {
    // The switcher snapshot is taken as the app leaves. A five-minute grace
    // period protects nothing if the chat list is legible in the switcher
    // for those five minutes.
    expect(shouldHideFromRecents(true)).toBe(true);
  });

  it('is left alone on a phone with no screen lock', () => {
    // Nothing to protect there, so blanking the preview would cost the
    // person their switcher thumbnail and buy them nothing.
    expect(shouldHideFromRecents(false)).toBe(false);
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
    expect(NO_DEVICE_LOCK_MESSAGE).toMatch(/screen lock/i);
    expect(NO_DEVICE_LOCK_MESSAGE).toMatch(/PIN|pattern|password|fingerprint/i);
  });
});

describe('the settings themselves', () => {
  it('start locked, and with message text off the lock screen', () => {
    // Both defaults are the cautious ones now. `hideNotificationContent`
    // used to default off so notifications looked normal out of the box; on
    // a product whose notifications quote work messages by name, that was
    // the wrong default.
    expect(DEFAULT_SETTINGS.delay).toBe('immediately');
    expect(DEFAULT_SETTINGS.hideNotificationContent).toBe(true);
  });

  it('has no on switch to be silently off', () => {
    // The regression this guards is not a behaviour, it is a shape: an
    // `enabled` field is what the broken write kept setting back to false.
    expect('enabled' in DEFAULT_SETTINGS).toBe(false);
  });

  it('offers immediately, one minute and five', () => {
    expect(LOCK_DELAYS).toEqual(['immediately', '1m', '5m']);
  });

  it('offers every delay with its own label', () => {
    const labels = LOCK_DELAYS.map(lockDelayLabel);
    expect(new Set(labels).size).toBe(LOCK_DELAYS.length);
    for (const label of labels) expect(label.length).toBeGreaterThan(0);
  });

  it('orders the delays from strictest to loosest', () => {
    // The order the settings screen renders them in. Strictest first, so
    // the safest option is the one somebody lands on.
    const periods = LOCK_DELAYS.map(graceMs);
    expect(periods).toEqual([...periods].sort((a, b) => a - b));
    // Not zero any more, and never zero again: `graceMs` floors every answer
    // at `MIN_GRACE_MS` so no caller can read a grace short enough for an OS
    // round trip to lock the app.
    expect(periods[0]).toBe(MIN_GRACE_MS);
  });

  it.each(LOCK_DELAYS)('%s is a real duration', (delay: LockDelay) => {
    expect(graceMs(delay)).toBeGreaterThanOrEqual(0);
    expect(Number.isFinite(graceMs(delay))).toBe(true);
  });
});

describe('what the gate shows', () => {
  function input(over: Partial<GateInput> = {}): GateInput {
    return {
      ready: true,
      auth: 'biometric',
      settings: settings(),
      leftAt: NOW - 1_000,
      now: NOW,
      unlocked: false,
      skippedThisLaunch: false,
      ...over,
    };
  }

  it('covers the screen until the keystore has answered', () => {
    // One frame of chat list and then a cover is the exact leak this exists
    // to prevent, and it is the frame a screenshot catches.
    expect(gateState(input({ ready: false }))).toBe('checking');
  });

  it('covers the screen until the platform has answered', () => {
    // The capability arrives separately from the settings, and "not yet
    // known" must not read as "cannot lock" — that would flash the
    // no-screen-lock screen at every launch on a phone that has one.
    expect(gateState(input({ auth: null }))).toBe('checking');
  });

  it('locks a cold start', () => {
    expect(gateState(input({ leftAt: null }))).toBe('locked');
  });

  it('opens once the unlock has been passed', () => {
    expect(gateState(input({ unlocked: true }))).toBe('open');
  });

  it('opens inside the grace period', () => {
    expect(
      gateState(input({ settings: settings({ delay: '5m' }), leftAt: NOW - 60_000 })),
    ).toBe('open');
  });

  describe('on a phone with no screen lock', () => {
    it('explains rather than locking somebody out', () => {
      // Locking here would be an app nobody can open: there is no
      // credential to satisfy it with.
      expect(gateState(input({ auth: 'none' }))).toBe('unavailable');
    });

    it('opens once this launch has been let past', () => {
      expect(gateState(input({ auth: 'none', skippedThisLaunch: true }))).toBe('open');
    });

    it('locks as soon as a screen lock exists, even mid-session', () => {
      // Somebody sent to the security settings comes back with a PIN. The
      // capability check comes before the skip for exactly this: having
      // declined earlier in the launch must not keep the app open once it
      // can be protected.
      expect(
        gateState(input({ auth: 'passcode', skippedThisLaunch: true, leftAt: null })),
      ).toBe('locked');
    });

    it('still covers the screen while the answer is unknown', () => {
      // `skippedThisLaunch` must not open the gate before the platform has
      // reported, or a phone that *can* lock would be briefly open on every
      // launch after one skip.
      expect(gateState(input({ auth: null, skippedThisLaunch: true }))).toBe('checking');
    });
  });
});

describe('reading what a previous build stored', () => {
  it('ignores the old on switch entirely', () => {
    // A record written while the lock was optional, with it switched off.
    // Honouring that `enabled: false` would mean an upgrade silently
    // un-locks the phones that most need locking.
    const stored = JSON.stringify({ enabled: false, delay: '1m' });
    expect(parseSettings(stored)).toEqual({
      delay: '1m',
      hideNotificationContent: true,
    });
  });

  it('keeps a fifteen-minute grace as five rather than resetting it', () => {
    // `15m` no longer exists. Falling back to the default would hand
    // somebody who chose the longest grace the shortest one, which is the
    // app getting stricter without being asked.
    expect(migrateDelay('15m')).toBe('5m');
    expect(parseSettings(JSON.stringify({ delay: '15m' })).delay).toBe('5m');
  });

  it('treats a record with no notification field as hiding content', () => {
    // `!== false`, not `=== true`. Every record written before this field
    // existed has to read as on, because on is the new default and the
    // direction to be wrong in.
    expect(parseSettings(JSON.stringify({ delay: '5m' })).hideNotificationContent).toBe(true);
  });

  it('honours an explicit refusal to hide content', () => {
    expect(
      parseSettings(JSON.stringify({ hideNotificationContent: false })).hideNotificationContent,
    ).toBe(false);
  });

  it('defaults an absent, empty or unreadable record', () => {
    for (const raw of [null, undefined, '', 'not json', '{"delay"', 'null', '42', '[]']) {
      expect(parseSettings(raw)).toEqual(DEFAULT_SETTINGS);
    }
  });

  it('defaults a delay it does not recognise', () => {
    expect(parseSettings(JSON.stringify({ delay: '2h' })).delay).toBe('immediately');
    expect(parseSettings(JSON.stringify({ delay: 60_000 })).delay).toBe('immediately');
  });
});
