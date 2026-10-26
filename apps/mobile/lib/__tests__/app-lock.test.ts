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
  DEFAULT_SETTINGS,
  NO_DEVICE_LOCK_MESSAGE,
  canLock,
  gateState,
  locksOnReturn,
  parseSettings,
  captureBlock,
  type AppLockSettings,
  type GateInput,
} from '../app-lock';

const NOW = 1_760_000_000_000;

function settings(over: Partial<AppLockSettings> = {}): AppLockSettings {
  return { ...DEFAULT_SETTINGS, ...over };
}

describe('leaving and coming back', () => {
  // This file used to have four describes here, for three grace periods, a
  // floor under them, and a clock that could move backwards. All of it is
  // gone, and what replaced it is one sentence: if the app left, it locks.
  //
  // The grace was a setting offering immediately, one minute or five, and
  // then a five-second floor under all three after "immediately" turned out
  // to mean zero and locked the app on every permission prompt. Both shapes
  // were wrong. The question "how long may my messages sit unlocked in the
  // background" is not one somebody with a reason to lock them wants a
  // slider for, and the real need the floor covered was never about elapsed
  // time — it was about telling our own dialogs apart from a departure,
  // which `systemUi` does directly. See `app-lock-system-ui.test.ts`.
  //
  // A pleasant consequence: there is no longer any arithmetic on the clock
  // here, so there is nothing for a backwards clock to break. The test that
  // covered that is gone because the hazard is.

  it('locks after any real departure, however brief', () => {
    expect(locksOnReturn({ leftAt: NOW, systemUi: false })).toBe(true);
  });

  it('does not lock when the departure was one of our own system screens', () => {
    expect(locksOnReturn({ leftAt: NOW, systemUi: true })).toBe(false);
  });

  it('has nothing to say when the app never left', () => {
    // Which is not the same as "does not lock": a cold start never reaches
    // this. `gateState` covers that from `unlocked` alone.
    expect(locksOnReturn({ leftAt: null, systemUi: false })).toBe(false);
  });
});

describe('blocking screen capture', () => {
  const looking = { canLockNow: true, covered: false, foreground: true, sensitive: false };

  it('does not block while somebody is looking at the app', () => {
    // The reported bug, and the whole point of the change. This answered
    // "block" for every phone with a PIN, which is to say always, so nobody
    // could take a screenshot of anything in Tok-Tok.
    expect(captureBlock(looking)).toBeNull();
  });

  it('blocks while the lock cover is up', () => {
    // The children stay mounted behind the cover, so a capture now is a
    // capture of exactly what the lock is for.
    expect(captureBlock({ ...looking, covered: true })).toBe('locked');
  });

  it('blocks as the app leaves, for the switcher thumbnail', () => {
    expect(captureBlock({ ...looking, foreground: false })).toBe('leaving');
  });

  it('leaves the thumbnail alone on a phone with no screen lock', () => {
    // Nothing to protect: there is no lock, so blanking the preview would
    // cost the thumbnail and buy nothing.
    expect(captureBlock({ ...looking, foreground: false, canLockNow: false })).toBeNull();
  });

  it('blocks when a screen asks, wherever the app is', () => {
    // The opt-in is about the content, so it holds in the foreground and on
    // a phone with no lock — neither of which is a statement about whether
    // this screen should be photographed.
    expect(captureBlock({ ...looking, sensitive: true })).toBe('sensitive-screen');
    expect(captureBlock({ ...looking, sensitive: true, canLockNow: false })).toBe(
      'sensitive-screen',
    );
  });

  it('still blocks while locked on a phone that cannot lock', () => {
    // Reachable: `gateState` shows the unavailable screen on such a phone,
    // and that screen is a cover like any other.
    expect(captureBlock({ ...looking, canLockNow: false, covered: true })).toBe('locked');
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
  it('keeps message text off the lock screen', () => {
    // The cautious default, and a change in direction:
    // `hideNotificationContent` used to default off so notifications looked
    // normal out of the box. On a product whose notifications quote work
    // messages by name, the normal-looking default was the wrong one.
    expect(DEFAULT_SETTINGS.hideNotificationContent).toBe(true);
  });

  it('has no on switch to be silently off', () => {
    // The regression this guards is not a behaviour, it is a shape: an
    // `enabled` field is what the broken write kept setting back to false.
    expect('enabled' in DEFAULT_SETTINGS).toBe(false);
  });

  it('has no delay to choose, because the behaviour is fixed', () => {
    // Also a shape rather than a behaviour. Three values were offered, then
    // a floor was put under all three, and then the whole question went:
    // leaving and returning always asks, like a payments app. A `delay`
    // field reappearing would mean the slider came back with it.
    expect('delay' in DEFAULT_SETTINGS).toBe(false);
  });

  it('is one field, so there is one thing to get wrong', () => {
    expect(Object.keys(DEFAULT_SETTINGS)).toEqual(['hideNotificationContent']);
  });
});

describe('what the gate shows', () => {
  function input(over: Partial<GateInput> = {}): GateInput {
    return {
      ready: true,
      auth: 'biometric',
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
    // `unlocked` starts false and nothing has unlocked it yet. There is no
    // `leftAt` to consult any more: the gate decides on the way out, and a
    // cold start never had a way out.
    expect(gateState(input())).toBe('locked');
  });

  it('opens once the unlock has been passed', () => {
    expect(gateState(input({ unlocked: true }))).toBe('open');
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
      expect(gateState(input({ auth: 'passcode', skippedThisLaunch: true }))).toBe('locked');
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
    expect(parseSettings(stored)).toEqual({ hideNotificationContent: true });
  });

  it('ignores a stored delay entirely', () => {
    // Three builds have written this record and the older two carry fields
    // that no longer mean anything: `enabled` from before the lock was
    // mandatory, `delay` from before the timing was fixed. There used to be
    // a migration mapping a retired `15m` onto `5m`, so that somebody who
    // had chosen the longest grace was not quietly given the shortest. With
    // no grace at all there is nothing to map onto, so both fields are
    // dropped rather than migrated — and the parse must not fail or carry
    // them forward.
    for (const stored of ['immediately', '1m', '5m', '15m', '2h', 60_000]) {
      const parsed = parseSettings(JSON.stringify({ delay: stored, enabled: false }));
      expect(parsed).toEqual(DEFAULT_SETTINGS);
      expect('delay' in parsed).toBe(false);
    }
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

});
