/**
 * The journey this whole change exists for:
 *
 *   start -> lock the screen -> wait -> unlock -> stop
 *
 * Nothing here can lock a real screen. What it can do is refuse to let the
 * duration be derived from anything that a locked screen stops — so the tests
 * below never advance a timer, and the numbers still have to come out right.
 * A implementation that counted ticks would fail every one of them.
 */

import { elapsedMs, planBackgroundRecording } from '../recording-session';

const MINUTE = 60_000;

describe('elapsedMs', () => {
  it('measures a recording that ran while nothing was ticking', () => {
    // Started, screen locked five seconds later, picked up twenty minutes
    // after that, stopped. No interval fired in between.
    const startedAt = 1_000_000;
    const stoppedAt = startedAt + 5_000 + 20 * MINUTE;

    expect(elapsedMs(startedAt, stoppedAt)).toBe(20 * MINUTE + 5_000);
  });

  it('does not care how many times it was asked along the way', () => {
    const startedAt = 1_000_000;
    // One reading during the recording, or a hundred, or none: the answer at
    // any instant depends only on that instant.
    const readings = [0, 250, 3_000, 47 * MINUTE].map((at) => elapsedMs(startedAt, startedAt + at));

    expect(readings).toEqual([0, 250, 3_000, 47 * MINUTE]);
  });

  it('survives a phone correcting its clock backwards mid-recording', () => {
    // `Date.now()` is not monotonic. A device that syncs its clock during a
    // long meeting can land behind where the recording started, and a negative
    // duration would reach the server as a recording claiming to be empty.
    const startedAt = 1_000_000;

    expect(elapsedMs(startedAt, startedAt - 90_000)).toBe(0);
  });

  it('reports zero at the instant it begins', () => {
    expect(elapsedMs(1_000_000, 1_000_000)).toBe(0);
  });
});

describe('planBackgroundRecording', () => {
  it('records in the background on Android once notifications are granted', () => {
    expect(
      planBackgroundRecording({ platform: 'android', notificationsGranted: true }),
    ).toEqual({ inBackground: true, warning: null });
  });

  it('still records on Android without notifications, and says what is lost', () => {
    // The important half. `prepareToRecordAsync` throws when background
    // recording is asked for without notification permission, so the choice
    // here is between a foreground-only recording and no recording at all.
    const plan = planBackgroundRecording({ platform: 'android', notificationsGranted: false });

    expect(plan.inBackground).toBe(false);
    expect(plan.warning).toMatch(/notifications are turned off/i);
    expect(plan.warning).toMatch(/leave the app/i);
  });

  it('does not hold iOS to a permission Android invented', () => {
    // iOS gates background audio on a capability in the build, not on a
    // runtime notification grant. Withholding it there would refuse a thing
    // the platform is perfectly willing to do.
    expect(planBackgroundRecording({ platform: 'ios', notificationsGranted: false })).toEqual({
      inBackground: true,
      warning: null,
    });
  });

  it('never returns a reassuring sentence when there is nothing wrong', () => {
    // Two ways of saying "fine" is one too many, and a screen that always has
    // a sentence to show trains people to stop reading it.
    for (const platform of ['android', 'ios']) {
      expect(planBackgroundRecording({ platform, notificationsGranted: true }).warning).toBeNull();
    }
  });
});
