/**
 * What the app believes about a ringing alarm, and what it owes the server.
 *
 * Kept separate from `alarms.ts` and from the native module on purpose: it is
 * the only part of this feature that can be reasoned about without a phone.
 * Everything else is Android — an exact alarm, a receiver, a foreground
 * service — and can only really be tested by holding a device at the moment
 * one goes off. This file is the decisions, as plain functions over plain
 * data, and `__tests__/alarm-ringer-state.test.ts` is where the edge cases
 * are pinned down.
 *
 * ## The thing that makes this non-trivial
 *
 * Outcomes arrive in two completely different situations, and the handling
 * has to be the same.
 *
 * With the app open, a reminder rings, the person presses Done, and an event
 * arrives while this code is watching. With the app killed — which is the
 * usual case, because a reminder at 7am rings on a phone nobody has touched
 * since midnight — the same press is written to disk by the service, the
 * process ends, and the press is read back hours later on the next launch.
 *
 * So the reducer cannot assume an outcome refers to whatever it thinks is
 * ringing. Most of the time it is idle and the outcome refers to something
 * that rang while it did not exist, and the reminder still has to be
 * completed on the server. A state machine that ignored outcomes it had no
 * matching `ring` for would silently drop every Done pressed on a closed
 * app, which is most of them.
 */
import type { AlarmOutcome } from 'alarm-ringer/src/AlarmRinger.types';

export type { AlarmOutcome };

/**
 * Whether this build rings alarms itself or falls back to a channel sound.
 *
 * `notification` is not a failure path to be embarrassed about — it is what
 * every build before this module did, and it still rings. What it cannot do
 * is stop before the file runs out.
 */
export type RingerMode = 'native' | 'notification';

export interface RingerCapability {
  /** `Platform.OS`. */
  platform: string;
  /** Whether the native module is present in this build. */
  moduleAvailable: boolean;
  /**
   * Whether the phone will honour an exact alarm.
   *
   * Does not decide the mode, and it is worth saying why: both paths go
   * through `AlarmManager` in the end, so when exact alarms are denied both
   * are equally inexact. Native is still the better of two degraded things
   * because it can at least be stopped. This is reported so the condition
   * can be surfaced, not to choose with.
   */
  exactAlarms: boolean;
}

export interface RingerPlan {
  mode: RingerMode;
  /**
   * Whether `alarms.ts` should keep scheduling local `expo-notifications`
   * alarms.
   *
   * False under `native`, and this is the single most important line in the
   * file. Leaving both on would schedule two alarms for one reminder: the
   * service's looping sound and the channel's sixty-second one, a fraction
   * of a second apart, and stopping one would not stop the other.
   */
  localNotifications: boolean;
  /** Conditions worth logging or showing, in the order they were found. */
  warnings: string[];
}

/**
 * Decide how this build should ring.
 *
 * Note what is *not* here: the sounding reminder channel is created either
 * way, because the server's push is a separate path from the local alarm and
 * still needs a sound. A reminder created on another device reaches a phone
 * that never scheduled anything for it, and that push is the only thing that
 * will ring — so silencing the channel under `native` would have traded one
 * silent case for another.
 */
export function planRinger(capability: RingerCapability): RingerPlan {
  const warnings: string[] = [];

  if (capability.platform !== 'android') {
    return {
      mode: 'notification',
      localNotifications: true,
      warnings: ['Alarms ring through a notification sound off Android.'],
    };
  }

  if (!capability.moduleAvailable) {
    warnings.push(
      'The alarm ringer is missing from this build, so reminders ring for the ' +
        'length of the sound and cannot be stopped early.',
    );
    return { mode: 'notification', localNotifications: true, warnings };
  }

  if (!capability.exactAlarms) {
    warnings.push(
      'Exact alarms are not permitted, so a reminder may ring late. Ringing ' +
        'natively anyway: an inexact alarm that stops is better than an ' +
        'inexact one that cannot.',
    );
  }

  return { mode: 'native', localNotifications: false, warnings };
}

// --- the ring itself --------------------------------------------------------

export type RingerState =
  | { status: 'idle' }
  | { status: 'ringing'; reminderId: string; since: number };

export const IDLE: RingerState = { status: 'idle' };

export type RingerEvent =
  | { type: 'ring'; reminderId: string; at: number }
  | { type: 'outcome'; reminderId: string; outcome: AlarmOutcome; at: number };

/**
 * Something the caller has to go and do, usually over the network.
 *
 * Returned rather than performed so the decisions stay testable. `alarms.ts`
 * is what turns these into API calls.
 */
export type RingerEffect =
  /** Tell the server this reminder is done. */
  | { type: 'complete'; reminderId: string }
  /** Tell the server it was put off. The phone has already re-armed itself. */
  | { type: 'snooze'; reminderId: string }
  /** Put the reminder on screen, because it is ringing right now. */
  | { type: 'present'; reminderId: string }
  /** The reminder list on this device is now wrong. */
  | { type: 'resync' };

export interface RingerTransition {
  state: RingerState;
  effects: RingerEffect[];
}

/**
 * Outcomes already acted on, so one press cannot complete a reminder twice.
 *
 * Needed because the two delivery paths overlap rather than being exclusive:
 * a person can press Done with the app open — the event arrives live — and
 * the service writes the same press to its queue, which is then drained on
 * the next foreground. Both are the same press and only one API call should
 * come out of it.
 *
 * Keyed by reminder *and* outcome, not by reminder alone: a reminder can
 * legitimately be snoozed at 7am and completed at 8am, and those are two
 * different things to report.
 */
export type SeenOutcomes = ReadonlySet<string>;

export function outcomeKey(reminderId: string, outcome: AlarmOutcome): string {
  return `${reminderId}:${outcome}`;
}

/**
 * Advance the machine by one event.
 *
 * Pure. `seen` is passed in and a new one comes back rather than being held
 * here, so a caller can persist it or throw it away.
 */
export function reduceRinger(
  state: RingerState,
  event: RingerEvent,
  seen: SeenOutcomes = new Set(),
): RingerTransition & { seen: SeenOutcomes } {
  if (event.type === 'ring') {
    // A second alarm while one is ringing. The newer one wins, matching what
    // the service does natively — it stops the old player and starts a new
    // one. No effect is produced for the one being displaced: it was
    // silenced, not dealt with, and the server should hear nothing about it.
    return {
      state: { status: 'ringing', reminderId: event.reminderId, since: event.at },
      effects: [{ type: 'present', reminderId: event.reminderId }],
      seen,
    };
  }

  const key = outcomeKey(event.reminderId, event.outcome);
  // Already acted on. Both delivery paths can carry the same press, and the
  // second one through must not produce a second API call.
  if (seen.has(key)) {
    return { state: stateAfterOutcome(state, event.reminderId), effects: [], seen };
  }

  const next = new Set(seen);
  next.add(key);

  return {
    state: stateAfterOutcome(state, event.reminderId),
    effects: effectsFor(event.reminderId, event.outcome),
    seen: next,
  };
}

/**
 * Where the machine lands after an outcome.
 *
 * Only the ringing reminder's own outcome ends the ring. An outcome for
 * something else is a drained press from a previous ring and says nothing
 * about what is sounding now — treating it as a stop would silence the
 * display of an alarm that is still going.
 */
function stateAfterOutcome(state: RingerState, reminderId: string): RingerState {
  if (state.status === 'ringing' && state.reminderId === reminderId) return IDLE;
  return state;
}

function effectsFor(reminderId: string, outcome: AlarmOutcome): RingerEffect[] {
  switch (outcome) {
    case 'done':
      return [{ type: 'complete', reminderId }, { type: 'resync' }];
    case 'snooze':
      // The phone has already re-armed itself natively, so this is only
      // about the server agreeing. `resync` follows because the due time the
      // server now holds is not the one this device had.
      return [{ type: 'snooze', reminderId }, { type: 'resync' }];
    case 'dismissed':
    case 'expired':
    case 'stopped':
      // Nothing to report. None of these say anything about the task — the
      // power button was pressed, nobody was there, or the app took over on
      // screen — and reporting them as progress is how a reminder somebody
      // slept through would get quietly ticked off.
      return [];
  }
}

/**
 * Turn a drained queue into work, oldest first.
 *
 * The queue is what the service wrote while nothing was listening, so this
 * runs on launch and on every foreground. Order matters: a reminder snoozed
 * at 7am and completed at 8am has to be reported in that order, or the
 * server ends up holding a snooze that happened after the completion.
 */
export function reduceDrained(
  state: RingerState,
  actions: readonly { reminderId: string; outcome: AlarmOutcome; atMs: number }[],
  seen: SeenOutcomes = new Set(),
): RingerTransition & { seen: SeenOutcomes } {
  const ordered = [...actions].sort((a, b) => a.atMs - b.atMs);
  let current = state;
  let currentSeen = seen;
  const effects: RingerEffect[] = [];

  for (const action of ordered) {
    const step = reduceRinger(
      current,
      {
        type: 'outcome',
        reminderId: action.reminderId,
        outcome: action.outcome,
        at: action.atMs,
      },
      currentSeen,
    );
    current = step.state;
    currentSeen = step.seen;
    effects.push(...step.effects);
  }

  return { state: current, effects: dedupeResync(effects), seen: currentSeen };
}

/**
 * One resync for a whole batch.
 *
 * Draining five outcomes at once is one request's worth of staleness, not
 * five. The resync is moved to the end because it should happen after the
 * completions it is meant to reflect.
 */
function dedupeResync(effects: RingerEffect[]): RingerEffect[] {
  const withoutResync = effects.filter((effect) => effect.type !== 'resync');
  const needed = effects.length !== withoutResync.length;
  return needed ? [...withoutResync, { type: 'resync' }] : withoutResync;
}
