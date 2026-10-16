/**
 * The bug that made the app unusable, and the rule that replaced it.
 *
 * On build 31 every system screen Tok-Tok opens for itself — the microphone
 * prompt, a file picker, the camera, a share sheet — locked the app when it
 * closed. With "lock immediately" the lock landed between the tap and the
 * result, every time, so recording and uploading a document were not awkward
 * but impossible. Unlocking then dropped the person on the first tab, because
 * the gate replaced the navigator instead of covering it.
 *
 * `AppState` cannot tell those two apart: pressing Home and being shown
 * Android's permission dialog are the same event.
 *
 * `systemUi` is the app saying "this was me" — set around every launch the
 * app makes itself, and believed however long it takes, because somebody can
 * sit on a permission prompt for a minute.
 *
 * There is no grace period. It was a setting with three values, then a floor
 * under all of them, and it is now gone entirely: leaving and returning always
 * asks, like a payments app. Which means `systemUi` is the only thing standing
 * between the app's own dialogs and a lock, and these tests are the whole of
 * its coverage.
 */
import { locksOnReturn } from '../app-lock';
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
      leftAt: NOW,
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
        leftAt: NOW,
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
  it('locks, however short it was', () => {
    // The behaviour is fixed now: leaving and coming back always asks. There
    // is no interval to be inside of.
    expect(locksOnReturn({ leftAt: NOW, systemUi: false })).toBe(true);
  });

  it('says nothing happened when nothing happened', () => {
    // A null `leftAt` is not "lock" here, and that is deliberate rather than
    // a gap. Two different situations produce it and they want opposite
    // answers, so each is decided somewhere it can be told apart:
    //
    // - a cold start never reaches this at all; `unlocked` starts false and
    //   `gateState` returns `locked` from that alone;
    // - a return from one of the app's own system screens reaches it with
    //   `unlocked` still true, and must not lock.
    //
    // Which is why the gate records *on the way out* whether the departure
    // was ours, and this only reads the conclusion.
    expect(locksOnReturn({ leftAt: null, systemUi: false })).toBe(false);
  });
});

describe('the flag beats any duration', () => {
  it('a flagged trip does not lock even after five minutes', () => {
    // Background location permission on Android 11+ opens a settings *page*,
    // so the app can be away for a minute while somebody finds the right
    // radio button. The flag is held across the await for exactly this, which
    // is also why the gate asks `expectingSystemUi` on the way out rather
    // than on the way back — the two-second tail would have expired.
    enterSystemUi();
    expect(
      locksOnReturn({ leftAt: NOW, systemUi: expectingSystemUi(NOW + 5 * 60_000) }),
    ).toBe(false);
  });
});
