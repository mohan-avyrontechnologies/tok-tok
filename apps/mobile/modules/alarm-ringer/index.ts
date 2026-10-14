/**
 * A reminder that rings like an alarm clock, and stops like one.
 *
 * ## What this replaces, and why it had to be native
 *
 * Reminders used to ring through a notification channel's sound. That works
 * when nothing is running, which is most of the time, and it cannot be
 * stopped — the system owns the player and never hands the app a reference
 * to it. Cancelling the notification does not stop it, and a channel's
 * settings are frozen at creation so it cannot be silenced afterwards.
 * Whatever the file's length was, that was the ring.
 *
 * Owning playback in JavaScript would have fixed stopping and broken
 * ringing: a reminder firing while the app is killed has no runtime to start
 * a player. The only arrangement that does both is the one every alarm clock
 * on Android uses, and it is what this module is — an exact alarm, a
 * `BroadcastReceiver` that needs no JavaScript, and a foreground service
 * holding a looping `MediaPlayer` on the alarm stream.
 *
 * ## The one thing to remember when calling this
 *
 * `drainActions` must be called when the app starts and on every foreground.
 * Done and Snooze are pressed on a notification with the app killed; the
 * service writes the press down and nothing else reads it. Skip the drain
 * and both buttons stop the sound and tell the server nothing — the reminder
 * stays open for ever and rings again tomorrow.
 *
 * ## Absent is a supported state
 *
 * Everything here is null-safe and the module is Android-only. An iOS build,
 * a web build, or a JavaScript bundle running against an older APK that was
 * compiled before this module existed must all still import and run — which
 * is also what makes the fallback in `lib/alarms.ts` possible. Call
 * `isAvailable()` to find out which world you are in; do not infer it from a
 * thrown error.
 */
import { NativeModule, requireNativeModule } from 'expo';
import { Platform } from 'react-native';

import type {
  AlarmStateEvent,
  PendingAlarmAction,
  ScheduledAlarm,
} from './src/AlarmRinger.types';

export * from './src/AlarmRinger.types';

type AlarmRingerEvents = {
  onAlarmState: (event: AlarmStateEvent) => void;
};

declare class AlarmRingerNativeModule extends NativeModule<AlarmRingerEvents> {
  isAvailable(): boolean;
  canScheduleExactAlarms(): boolean;
  ringing(): string | null;
  schedule(
    reminderId: string,
    title: string,
    body: string,
    atMs: number,
    maxRingMs: number,
  ): Promise<void>;
  cancel(reminderId: string): Promise<void>;
  cancelAll(): Promise<void>;
  scheduled(): Promise<ScheduledAlarm[]>;
  stop(): Promise<void>;
  drainActions(): Promise<PendingAlarmAction[]>;
}

/**
 * Null off Android and on any build that does not contain the module.
 *
 * `requireNativeModule` throws rather than returning null, so this is a
 * try/catch. The second case is the one that matters in practice: an
 * over-the-air JavaScript update can reach an installed APK built before
 * this module existed, and `runtimeVersion` is what is supposed to prevent
 * that. This is the belt to that braces — if the guard is ever got wrong,
 * reminders fall back to the old channel sound instead of crashing on
 * launch.
 */
const native: AlarmRingerNativeModule | null = (() => {
  if (Platform.OS !== 'android') return null;
  try {
    return requireNativeModule<AlarmRingerNativeModule>('AlarmRinger');
  } catch {
    return null;
  }
})();

/** Whether this build can ring alarms itself. */
export function isAvailable(): boolean {
  return native?.isAvailable() ?? false;
}

/**
 * Whether the phone will honour an exact alarm.
 *
 * Worth checking because the failure is silent: denied, `AlarmManager`
 * accepts the request and downgrades it to an inexact alarm, which under
 * Doze means "whenever, probably when the screen next comes on". The alarm
 * reads as scheduled and rings late or not at all.
 */
export function canScheduleExactAlarms(): boolean {
  return native?.canScheduleExactAlarms() ?? false;
}

/** The reminder ringing right now, if any. */
export function ringing(): string | null {
  return native?.ringing() ?? null;
}

/**
 * Arm one alarm. Replaces any alarm already held for the same reminder.
 *
 * Rejects for a time in the past rather than firing immediately, which is
 * what `AlarmManager` would do on its own.
 *
 * `maxRingMs` is how long it rings before giving up, stored with the alarm
 * rather than read from a constant at firing time. It travels per alarm
 * because the alternative is a setting the service reads when it starts, and
 * the service starts in a process that has no JavaScript and no access to
 * what the person chose — see `ringMinutes` in `lib/playback.ts`.
 */
export async function schedule(
  reminderId: string,
  title: string,
  body: string,
  atMs: number,
  maxRingMs: number,
): Promise<void> {
  if (!native) throw new Error('The alarm ringer is not available in this build.');
  return native.schedule(reminderId, title, body, atMs, maxRingMs);
}

export async function cancel(reminderId: string): Promise<void> {
  await native?.cancel(reminderId);
}

export async function cancelAll(): Promise<void> {
  await native?.cancelAll();
}

export async function scheduled(): Promise<ScheduledAlarm[]> {
  return (await native?.scheduled()) ?? [];
}

/** Stop whatever is ringing, because the app is dealing with it on screen. */
export async function stop(): Promise<void> {
  await native?.stop();
}

/**
 * Collect what people pressed while nothing was listening, and clear it.
 *
 * Call on launch and on every foreground. Emptied by reading, so two callers
 * cannot both act on one press.
 */
export async function drainActions(): Promise<PendingAlarmAction[]> {
  return (await native?.drainActions()) ?? [];
}

/**
 * Hear about a ring that happens while the app is open.
 *
 * Only fires while this process is alive, which is the minority of the time
 * an alarm might ring — `drainActions` is the path that always works. This
 * exists so a reminder ringing with the app on screen can be reflected
 * immediately rather than on the next foreground.
 */
export function addAlarmStateListener(listener: (event: AlarmStateEvent) => void) {
  return native?.addListener('onAlarmState', listener) ?? { remove() {} };
}
