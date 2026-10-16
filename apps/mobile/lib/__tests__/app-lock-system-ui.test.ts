/**
 * The bug that made the app unusable, pinned from three directions.
 *
 * On build 31 every system screen Tok-Tok opens for itself — the microphone
 * prompt, a file picker, the camera, a share sheet — locked the app when it
 * closed. With "lock immediately" the lock landed between the tap and the
 * result, every time, so recording and uploading a document were not awkward
 * but impossible. Unlocking then dropped the person on the first tab, because
 * the gate replaced the navigator instead of covering it.
 *
 * `AppState` cannot tell those two apart: pressing Home and being shown
 * Android's permission dialog are the same event. So there are two defences,
 * different in kind, and both are tested here.
 *
 * **`systemUi`** is the app saying "this was me" — set around every launch
 * the app makes itself, and believed however long it takes, because somebody
 * can sit on a permission prompt for a minute.
 *
 * **The grace floor** catches the launches nobody has thought to flag yet. It
 * is the backstop, not the mechanism.
 */
import { DEFAULT_SETTINGS, MIN_GRACE_MS, graceMs, locksOnReturn } from '../app-lock';
import {
  TAIL_MS,
  enterSystemUi,
  expectingSystemUi,
  leaveSystemUi,
  resetSystemUi,
} from '../system-ui';

const NOW = 1_760_000_000_000;

beforeEach(() => resetSystemUi());

describe('a round trip through our own system screen', () => {
  it('does not lock, however long the dialog was up', () => {
    // The whole bug. Somebody taps the microphone button, reads the
    // permission dialog, thinks about it, and taps Allow forty seconds later.
    enterSystemUi();
    const returned = locksOnReturn({
      settings: DEFAULT_SETTINGS,
      leftAt: NOW,
      now: NOW + 40_000,
      systemUi: expectingSystemUi(NOW + 40_000),
    });
    expect(returned).toBe(false);
  });

  it('does not lock when the flag is still in its tail', () => {
    // `AppState` reports `active` a beat *after* the promise resolves, and
    // routinely in that order on Android. Clearing the flag the instant the
    // promise settles would clear it just before the event that reads it.
    enterSystemUi();
    leaveSystemUi(NOW);
    expect(expectingSystemUi(NOW + TAIL_MS - 1)).toBe(true);
    expect(
      locksOnReturn({
        settings: DEFAULT_SETTINGS,
        leftAt: NOW,
        now: NOW + TAIL_MS - 1,
        systemUi: expectingSystemUi(NOW + TAIL_MS - 1),
      }),
    ).toBe(false);
  });

  it('stops believing the flag once the tail has passed', () => {
    // Otherwise the window is a hole somebody could walk out of the app
    // through, and a lock that never engages is not a lock.
    enterSystemUi();
    leaveSystemUi(NOW);
    expect(expectingSystemUi(NOW + TAIL_MS + 1)).toBe(false);
  });

  it('handles nested launches, which is why it counts rather than flags', () => {
    // Attaching a document asks for a permission and then opens a picker. A
    // boolean set by the second and cleared by the first would leave the
    // window open — and an open window means the lock never engages.
    enterSystemUi();
    enterSystemUi();
    leaveSystemUi(NOW);
    expect(expectingSystemUi(NOW + TAIL_MS + 1)).toBe(true);
    leaveSystemUi(NOW);
    expect(expectingSystemUi(NOW + TAIL_MS + 1)).toBe(false);
  });

  it('survives an unbalanced release', () => {
    // A double `finally`, or a callback that fires twice. A negative count
    // would make the next genuine launch look like no launch at all.
    leaveSystemUi(NOW);
    leaveSystemUi(NOW);
    enterSystemUi();
    expect(expectingSystemUi(NOW)).toBe(true);
  });
});

describe('a real departure', () => {
  it('locks once past the grace, with nothing claiming it was ours', () => {
    expect(
      locksOnReturn({
        settings: DEFAULT_SETTINGS,
        leftAt: NOW,
        now: NOW + MIN_GRACE_MS + 1,
        systemUi: false,
      }),
    ).toBe(true);
  });

  it('does not lock inside the grace even on "immediately"', () => {
    // The floor. "Immediately" meant zero, and zero is what made every
    // unflagged OS round trip lock the app.
    expect(DEFAULT_SETTINGS.delay).toBe('immediately');
    expect(
      locksOnReturn({
        settings: DEFAULT_SETTINGS,
        leftAt: NOW,
        now: NOW + MIN_GRACE_MS - 1,
        systemUi: false,
      }),
    ).toBe(false);
  });

  it('never reports a grace of zero for any setting', () => {
    for (const delay of ['immediately', '1m', '5m'] as const) {
      expect(graceMs(delay)).toBeGreaterThanOrEqual(MIN_GRACE_MS);
    }
  });

  it('locks a cold start, which has no departure to measure', () => {
    expect(
      locksOnReturn({ settings: DEFAULT_SETTINGS, leftAt: null, now: NOW, systemUi: false }),
    ).toBe(true);
  });

  it('locks when the clock went backwards', () => {
    // A timezone change or a hand-set date. Read as "no time has passed" it
    // would hold the app open indefinitely, so it is read as unknown.
    expect(
      locksOnReturn({
        settings: DEFAULT_SETTINGS,
        leftAt: NOW,
        now: NOW - 60_000,
        systemUi: false,
      }),
    ).toBe(true);
  });

  it('respects a longer chosen delay', () => {
    const fiveMinutes = { ...DEFAULT_SETTINGS, delay: '5m' as const };
    expect(
      locksOnReturn({
        settings: fiveMinutes,
        leftAt: NOW,
        now: NOW + 60_000,
        systemUi: false,
      }),
    ).toBe(false);
    expect(
      locksOnReturn({
        settings: fiveMinutes,
        leftAt: NOW,
        now: NOW + 6 * 60_000,
        systemUi: false,
      }),
    ).toBe(true);
  });
});

describe('the flag beats the clock', () => {
  it('a flagged trip does not lock even past a long delay', () => {
    // Background location permission on Android 11+ opens a settings *page*,
    // so the app can be away for a minute while somebody finds the right
    // radio button. The flag is held across the await for exactly this.
    enterSystemUi();
    expect(
      locksOnReturn({
        settings: DEFAULT_SETTINGS,
        leftAt: NOW,
        now: NOW + 5 * 60_000,
        systemUi: expectingSystemUi(NOW + 5 * 60_000),
      }),
    ).toBe(false);
  });
});
