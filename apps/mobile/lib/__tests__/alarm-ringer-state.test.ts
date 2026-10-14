/**
 * The alarm's decisions, which are the only part of it a test can reach.
 *
 * Everything else about ringing is Android — an exact alarm, a manifest
 * receiver, a foreground service holding a `MediaPlayer` — and can only
 * honestly be checked by holding a phone at the moment one goes off. What is
 * here is the logic that decides whether to ring natively at all, and what
 * the app owes the server once somebody has pressed something.
 *
 * The cases worth the most are the ones that come from the app being dead
 * when the button was pressed, because that is the normal case and it is the
 * one where every obvious implementation is wrong.
 */
import {
  IDLE,
  outcomeKey,
  planRinger,
  reduceDrained,
  reduceRinger,
  type RingerState,
} from '../alarm-ringer-state';

const ANDROID = { platform: 'android', moduleAvailable: true, exactAlarms: true };

describe('choosing how to ring', () => {
  it('rings natively when the module is there', () => {
    const plan = planRinger(ANDROID);
    expect(plan.mode).toBe('native');
    expect(plan.warnings).toEqual([]);
  });

  it('stops scheduling notification alarms once it rings natively', () => {
    // The most important line in the plan. Both paths on at once would mean
    // two alarms for one reminder — the service's looping sound and the
    // channel's sixty-second one — and stopping either would leave the other
    // going.
    expect(planRinger(ANDROID).localNotifications).toBe(false);
  });

  it('falls back to the notification sound when the module is missing', () => {
    // An older APK reached by a JavaScript update. It still rings; it just
    // cannot stop early.
    const plan = planRinger({ ...ANDROID, moduleAvailable: false });
    expect(plan.mode).toBe('notification');
    expect(plan.localNotifications).toBe(true);
    expect(plan.warnings).toHaveLength(1);
  });

  it('falls back off Android', () => {
    const plan = planRinger({ platform: 'ios', moduleAvailable: false, exactAlarms: false });
    expect(plan.mode).toBe('notification');
    expect(plan.localNotifications).toBe(true);
  });

  it('still rings natively when exact alarms are denied, and says so', () => {
    // Both paths go through AlarmManager, so denied exact alarms make both
    // inexact. Native is the better of two degraded things because it can be
    // stopped — falling back here would give up stopping for nothing.
    const plan = planRinger({ ...ANDROID, exactAlarms: false });
    expect(plan.mode).toBe('native');
    expect(plan.localNotifications).toBe(false);
    expect(plan.warnings.join(' ')).toMatch(/late/i);
  });
});

describe('a ring that somebody is there for', () => {
  it('puts the reminder on screen', () => {
    const step = reduceRinger(IDLE, { type: 'ring', reminderId: 'r1', at: 1_000 });
    expect(step.state).toEqual({ status: 'ringing', reminderId: 'r1', since: 1_000 });
    expect(step.effects).toEqual([{ type: 'present', reminderId: 'r1' }]);
  });

  it('completes the reminder on Done, and resyncs', () => {
    const ringing = reduceRinger(IDLE, { type: 'ring', reminderId: 'r1', at: 1_000 });
    const done = reduceRinger(
      ringing.state,
      { type: 'outcome', reminderId: 'r1', outcome: 'done', at: 2_000 },
      ringing.seen,
    );
    expect(done.state).toEqual(IDLE);
    expect(done.effects).toEqual([
      { type: 'complete', reminderId: 'r1' },
      { type: 'resync' },
    ]);
  });

  it('tells the server about a snooze without re-arming anything itself', () => {
    // The service has already set the next alarm natively, which is what
    // makes snooze work on an offline phone with the app killed. All that is
    // left is for the other devices to agree.
    const step = reduceRinger(
      { status: 'ringing', reminderId: 'r1', since: 0 },
      { type: 'outcome', reminderId: 'r1', outcome: 'snooze', at: 1 },
    );
    expect(step.effects).toEqual([{ type: 'snooze', reminderId: 'r1' }, { type: 'resync' }]);
  });

  it.each(['dismissed', 'expired', 'stopped'] as const)(
    'reports nothing to the server for %s',
    (outcome) => {
      // None of these say anything about the task. The power button was
      // pressed, nobody was there, or the app took over on screen — and
      // reporting any of them as progress would tick off the reminder
      // somebody was least awake for.
      const step = reduceRinger(
        { status: 'ringing', reminderId: 'r1', since: 0 },
        { type: 'outcome', reminderId: 'r1', outcome, at: 1 },
      );
      expect(step.state).toEqual(IDLE);
      expect(step.effects).toEqual([]);
    },
  );
});

describe('a ring that nobody was there for', () => {
  it('still completes a reminder whose Done arrived while idle', () => {
    // The case the whole design turns on. A reminder rang at 7am with the
    // app killed, Done was pressed on the notification, and this runs at
    // 9am on the next launch. A machine that ignored outcomes it had no
    // matching ring for would drop every press made on a closed app, which
    // is most of them.
    const step = reduceRinger(IDLE, {
      type: 'outcome',
      reminderId: 'r1',
      outcome: 'done',
      at: 5_000,
    });
    expect(step.state).toEqual(IDLE);
    expect(step.effects).toEqual([
      { type: 'complete', reminderId: 'r1' },
      { type: 'resync' },
    ]);
  });

  it('does not silence an alarm that is ringing now', () => {
    // Drained presses refer to earlier rings. One arriving while something
    // else is sounding says nothing about the current alarm, and treating it
    // as a stop would take a live alarm off the screen.
    const ringing: RingerState = { status: 'ringing', reminderId: 'r2', since: 9_000 };
    const step = reduceRinger(ringing, {
      type: 'outcome',
      reminderId: 'r1',
      outcome: 'done',
      at: 5_000,
    });
    expect(step.state).toEqual(ringing);
    expect(step.effects).toEqual([
      { type: 'complete', reminderId: 'r1' },
      { type: 'resync' },
    ]);
  });
});

describe('not acting on the same press twice', () => {
  it('ignores a repeat of an outcome it has already handled', () => {
    // The two delivery paths overlap rather than being exclusive: a press
    // made with the app open arrives live *and* is written to the queue the
    // service drains later. One press, one API call.
    const first = reduceRinger(IDLE, {
      type: 'outcome',
      reminderId: 'r1',
      outcome: 'done',
      at: 1,
    });
    expect(first.effects).toHaveLength(2);

    const again = reduceRinger(
      first.state,
      { type: 'outcome', reminderId: 'r1', outcome: 'done', at: 1 },
      first.seen,
    );
    expect(again.effects).toEqual([]);
  });

  it('treats a snooze and a later completion as two different things', () => {
    // Keyed by reminder and outcome rather than by reminder alone. Snoozed
    // at 7am, completed at 8am is an ordinary morning.
    const snoozed = reduceRinger(IDLE, {
      type: 'outcome',
      reminderId: 'r1',
      outcome: 'snooze',
      at: 1,
    });
    const completed = reduceRinger(
      snoozed.state,
      { type: 'outcome', reminderId: 'r1', outcome: 'done', at: 2 },
      snoozed.seen,
    );
    expect(completed.effects).toEqual([
      { type: 'complete', reminderId: 'r1' },
      { type: 'resync' },
    ]);
  });

  it('keys outcomes by reminder and outcome together', () => {
    expect(outcomeKey('r1', 'done')).not.toBe(outcomeKey('r1', 'snooze'));
    expect(outcomeKey('r1', 'done')).not.toBe(outcomeKey('r2', 'done'));
  });
});

describe('two alarms at the same minute', () => {
  it('lets the newer one win and says nothing about the older', () => {
    // Matches what the service does natively: it stops the old player and
    // starts a new one. The displaced alarm was silenced, not dealt with, so
    // the server hears nothing about it.
    const first = reduceRinger(IDLE, { type: 'ring', reminderId: 'r1', at: 1_000 });
    const second = reduceRinger(
      first.state,
      { type: 'ring', reminderId: 'r2', at: 1_000 },
      first.seen,
    );
    expect(second.state).toEqual({ status: 'ringing', reminderId: 'r2', since: 1_000 });
    expect(second.effects).toEqual([{ type: 'present', reminderId: 'r2' }]);
  });
});

describe('draining what the service wrote down', () => {
  it('reports oldest first, whatever order they come back in', () => {
    // A reminder snoozed at 7am and completed at 8am has to be reported in
    // that order, or the server is left holding a snooze that happened after
    // the completion.
    const step = reduceDrained(IDLE, [
      { reminderId: 'r1', outcome: 'done', atMs: 8_000 },
      { reminderId: 'r1', outcome: 'snooze', atMs: 7_000 },
    ]);
    expect(step.effects.filter((e) => e.type !== 'resync')).toEqual([
      { type: 'snooze', reminderId: 'r1' },
      { type: 'complete', reminderId: 'r1' },
    ]);
  });

  it('resyncs once for the whole batch, at the end', () => {
    // Five outcomes is one request's worth of staleness, and the resync
    // belongs after the completions it is meant to reflect.
    const step = reduceDrained(IDLE, [
      { reminderId: 'r1', outcome: 'done', atMs: 1 },
      { reminderId: 'r2', outcome: 'done', atMs: 2 },
      { reminderId: 'r3', outcome: 'snooze', atMs: 3 },
    ]);
    const resyncs = step.effects.filter((e) => e.type === 'resync');
    expect(resyncs).toHaveLength(1);
    expect(step.effects[step.effects.length - 1]).toEqual({ type: 'resync' });
  });

  it('asks for nothing when there is nothing to report', () => {
    // An empty drain is the common case — every foreground where no alarm
    // rang — and it must not produce a request.
    expect(reduceDrained(IDLE, []).effects).toEqual([]);
    expect(
      reduceDrained(IDLE, [{ reminderId: 'r1', outcome: 'dismissed', atMs: 1 }]).effects,
    ).toEqual([]);
  });

  it('ends the ring if the drained press was for what is sounding', () => {
    // The app was open, the alarm was ringing, and the press came through
    // the queue rather than the live event — a foreground that happened in
    // between. The ring is over either way.
    const step = reduceDrained({ status: 'ringing', reminderId: 'r1', since: 0 }, [
      { reminderId: 'r1', outcome: 'done', atMs: 1 },
    ]);
    expect(step.state).toEqual(IDLE);
  });

  it('does not act twice on a press already handled live', () => {
    const live = reduceRinger(IDLE, {
      type: 'outcome',
      reminderId: 'r1',
      outcome: 'done',
      at: 1,
    });
    const drained = reduceDrained(
      live.state,
      [{ reminderId: 'r1', outcome: 'done', atMs: 1 }],
      live.seen,
    );
    expect(drained.effects).toEqual([]);
  });
});

describe('what the server is told', () => {
  /**
   * `ringsExactly` in `alarms.ts` is the stricter of the two questions and
   * the one that reaches the server as `rings_natively`. It decides whether
   * the reminder sweep stops sending a sound of its own, so getting it wrong
   * in one direction is a reminder that rings twice and in the other a
   * reminder that never makes a noise at all.
   *
   * The function itself needs the native module, so what is pinned here is
   * the rule it implements — that `planRinger` saying "native" is necessary
   * but not sufficient, and exact alarms are the other half.
   */
  const ringsExactly = (capability: {
    platform: string;
    moduleAvailable: boolean;
    exactAlarms: boolean;
  }) => planRinger(capability).mode === 'native' && capability.exactAlarms;

  it('is claimed only with the module and the permission together', () => {
    expect(ringsExactly({ platform: 'android', moduleAvailable: true, exactAlarms: true })).toBe(
      true,
    );
  });

  it('is not claimed when exact alarms are denied, even though it rings natively', () => {
    // The case that makes this a separate question. The ringer still runs —
    // and is still the better path, which is why `planRinger` stays native —
    // but AlarmManager will defer an inexact alarm under Doze, so the phone
    // may ring late or not at all. Telling the server to go silent beside
    // that would turn a late reminder into no reminder.
    const capability = { platform: 'android', moduleAvailable: true, exactAlarms: false };
    expect(planRinger(capability).mode).toBe('native');
    expect(ringsExactly(capability)).toBe(false);
  });

  it('is not claimed without the module, whatever the permission says', () => {
    expect(
      ringsExactly({ platform: 'android', moduleAvailable: false, exactAlarms: true }),
    ).toBe(false);
  });

  it('is not claimed off Android', () => {
    expect(ringsExactly({ platform: 'ios', moduleAvailable: true, exactAlarms: true })).toBe(
      false,
    );
  });
});
