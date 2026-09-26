/**
 * Reminders that go off, on the phone, whether or not anything is listening.
 *
 * The server already knows when a reminder is due and emits `reminder:due`
 * over the socket — but a socket only exists while the app is open and the
 * network is up. A reminder that only fires when you are already looking at
 * the app is not a reminder. So every future reminder is *also* scheduled
 * locally, with Android's own alarm manager holding it: the phone rings at
 * eleven whether Tok-Tok is running, backgrounded, killed, or offline in a
 * basement.
 *
 * That makes the phone the source of truth for *ringing* while the server
 * stays the source of truth for *the reminders themselves*. The two are
 * reconciled by throwing away every scheduled alarm and rebuilding from the
 * list each time it changes — see `sync`. Reconciling by diffing would be
 * faster and would drift; at these volumes the difference is imperceptible
 * and correctness is not.
 *
 * Firebase push (`push.ts`) covers what this cannot: a reminder created on
 * another device while this phone was asleep, which was never in a list this
 * app had a chance to sync. The two overlap for any reminder the phone did
 * know about, and the overlap is resolved by both using the reminder's id as
 * the notification's tag — Android replaces rather than stacks, so one entry
 * appears however many paths delivered it.
 *
 * ## Why the manifest asks for USE_EXACT_ALARM
 *
 * None of the above happens on time without it, and the failure is silent.
 * `expo-notifications` schedules through Android's alarm manager like this
 * (ExpoSchedulingDelegate.setupAlarm):
 *
 *     if (SDK_INT < S || alarmManager.canScheduleExactAlarms())
 *         setExactAndAllowWhileIdle(...)   // rings at the minute
 *     else
 *         setAndAllowWhileIdle(...)        // rings whenever Android likes
 *
 * `SCHEDULE_EXACT_ALARM` alone used to be enough. On Android 14 and 15 it is
 * denied by default and has to be granted by hand in system settings, so
 * `canScheduleExactAlarms()` returns false, the second branch is taken, and
 * every alarm becomes inexact — which in Doze means batched, deferred, and
 * in practice delivered when the phone is next unlocked. Nothing throws and
 * nothing is logged: `scheduleNotificationAsync` resolves, the alarm is
 * listed as scheduled, and it simply does not ring at eleven.
 *
 * `USE_EXACT_ALARM` is granted at install with no settings trip, which is
 * what a reminder app needs — the whole promise is a named moment. The
 * trade is that Google restricts it to alarm and calendar apps on the Play
 * Store, so if Tok-Tok is ever published there this has to become the
 * grant-in-settings flow instead. Worth knowing before that day rather than
 * during review.
 */

import * as Notifications from "expo-notifications";
import { Platform } from "react-native";

import { api } from "./api";
import type { Reminder } from "./reminders";

/**
 * The phone's own zone. Duplicated from `reminders.ts` rather than imported,
 * because that module imports this one and a value import back would close
 * the cycle. Four lines is cheaper than the indirection that would avoid it.
 */
function deviceZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Kolkata";
  } catch {
    return "Asia/Kolkata";
  }
}

/** Ties a scheduled notification back to the reminder that created it. */
const REMINDER_ID = "reminderId";

/**
 * Android puts every notification in a channel, and the channel — not the
 * app — owns whether it makes a sound, vibrates, or appears over whatever is
 * on screen. Created once at startup; changing these values later has no
 * effect on a channel that already exists, which is why importance is set as
 * high as it goes now rather than being tuned later.
 *
 * Both names are also written into the server's push payloads — see
 * `REMINDER_CHANNEL` in the reminder sweep and `MESSAGE_CHANNEL` in the push
 * task. A name the device does not know falls back to a silent default, so
 * these two strings have to agree across the two codebases.
 */
export const CHANNELS = {
  // The suffix is not decoration. Android freezes a channel's settings the
  // moment it is created and ignores every later change — importance, sound,
  // vibration, all of it. A phone that installed an early build keeps that
  // build's channel forever, and no amount of correcting this code reaches
  // it. The only way to ship new settings is to ship a new id.
  //
  // So: bump the suffix whenever the settings below change, and delete the
  // previous id in `prepare` so the person is not left with two entries in
  // their notification settings, one of them dead.
  reminder: "reminders-v2",
  message: "messages",
} as const;

/** Channel ids this app used to create, deleted on sight. */
const RETIRED_CHANNELS = ["reminders"];

let ready: Promise<boolean> | null = null;

/**
 * Ask for permission and prepare the channels. Idempotent, and cached: the
 * result is the same for the life of the process and the dialog must not be
 * raised twice.
 *
 * Also called by `push.register`, which needs the channels to exist before a
 * server payload can name one.
 */
export function prepare(): Promise<boolean> {
  ready ??= (async () => {
    if (Platform.OS === "android") {
      await Notifications.setNotificationChannelAsync(CHANNELS.reminder, {
        name: "Reminders",
        // MAX rather than HIGH: this is the difference between a heads-up
        // banner with a sound and a silent line in the shade.
        importance: Notifications.AndroidImportance.MAX,
        sound: "default",
        vibrationPattern: [0, 400, 200, 400],
        enableVibrate: true,
        lockscreenVisibility:
          Notifications.AndroidNotificationVisibility.PUBLIC,
        bypassDnd: false,
        // Played on the alarm stream, not the notification stream. A
        // reminder is a thing the person asked to be interrupted by at a
        // named moment, and the notification stream is the one people turn
        // down to nothing — so a phone whose notification volume is at zero,
        // which is most phones in a meeting, rang silently. The alarm stream
        // is separate and is the one nobody mutes, because it is what wakes
        // them up.
        audioAttributes: {
          usage: Notifications.AndroidAudioUsage.ALARM,
          contentType: Notifications.AndroidAudioContentType.SONIFICATION,
        },
      });

      // The previous channel id, if this phone still has it. Left alone it
      // would sit in the person's notification settings forever, described
      // as "Reminders", controlling nothing.
      for (const retired of RETIRED_CHANNELS) {
        await Notifications.deleteNotificationChannelAsync(retired).catch(
          () => {},
        );
      }
      // Messages get their own, one step quieter and with a shorter buzz. A
      // reminder is something the person asked to be interrupted by at a
      // named moment; a message is somebody else's timing, and giving both
      // the same weight is how a chat app becomes one you mute.
      await Notifications.setNotificationChannelAsync(CHANNELS.message, {
        name: "Messages",
        importance: Notifications.AndroidImportance.HIGH,
        sound: "default",
        vibrationPattern: [0, 250],
        // PRIVATE: the sender's name shows on a locked screen, the message
        // body does not. A phone on a desk should not read out a private
        // conversation to whoever walks past it.
        lockscreenVisibility:
          Notifications.AndroidNotificationVisibility.PRIVATE,
        bypassDnd: false,
      });
    }

    const existing = await Notifications.getPermissionsAsync();
    // Asking again when it has already been refused shows nothing and
    // returns the refusal, so this is cheap rather than annoying.
    const granted =
      existing.granted ||
      (await Notifications.requestPermissionsAsync()).granted;
    return granted;
  })();
  return ready;
}

/**
 * Show reminders that arrive while the app is open, rather than swallowing
 * them.
 *
 * The default is to stay silent in the foreground, on the reasoning that the
 * app can present the news itself. For a reminder that reasoning is wrong:
 * the point is to interrupt, and someone reading a thread at eleven needs
 * the eleven o'clock alarm as much as someone whose phone is in a pocket.
 */
export function presentEvenWhenOpen(): void {
  Notifications.setNotificationHandler({
    handleNotification: async () => ({
      shouldShowBanner: true,
      shouldShowList: true,
      shouldPlaySound: true,
      shouldSetBadge: false,
    }),
  });
}

/** Everything currently scheduled by us, keyed by reminder. */
async function scheduled(): Promise<Map<string, string>> {
  const all = await Notifications.getAllScheduledNotificationsAsync();
  const mine = new Map<string, string>();
  for (const item of all) {
    const id = item.content.data?.[REMINDER_ID];
    if (typeof id === "string") mine.set(id, item.identifier);
  }
  return mine;
}

/**
 * Which of these deserve an alarm.
 *
 * Pure, and exported, because it is the only part of this module with a
 * decision in it — everything else is talking to the platform. Two rules:
 *
 * - `pending` only. A completed or cancelled reminder is finished with, and
 *   a `paused` one is precisely a reminder somebody asked not to be
 *   interrupted by.
 * - The future only. Scheduling something for a moment that has passed fires
 *   it immediately on some platforms and drops it silently on others, and
 *   neither is what anybody asked for. A reminder that came due while the
 *   app was closed is history, not an alarm.
 */
export function dueForAlarm(
  reminders: Reminder[],
  now: number = Date.now(),
): Reminder[] {
  return reminders.filter(
    (reminder) =>
      reminder.status === "pending" &&
      new Date(reminder.due_at).getTime() > now,
  );
}

/**
 * Make the phone's alarms match this list of reminders.
 *
 * Only what is still in the future gets an alarm: scheduling something for a
 * moment that has passed either fires immediately or is silently dropped,
 * depending on the platform, and neither is what anybody asked for.
 *
 * Returns how many are set, which is the only thing worth knowing from
 * outside — and is what a test can assert on.
 */
export async function sync(reminders: Reminder[]): Promise<number> {
  if (!(await prepare())) return 0;

  const existing = await scheduled();
  const wanted = dueForAlarm(reminders);
  const wantedIds = new Set(wanted.map((reminder) => reminder.id));

  // Anything we scheduled that is no longer wanted — completed, cancelled,
  // snoozed to a new time, or deleted on another device.
  await Promise.all(
    [...existing.entries()]
      .filter(([reminderId]) => !wantedIds.has(reminderId))
      .map(([, handle]) =>
        Notifications.cancelScheduledNotificationAsync(handle),
      ),
  );

  await Promise.all(
    wanted.map(async (reminder) => {
      const handle = existing.get(reminder.id);
      // Rescheduled rather than left alone even when one exists: the time
      // may have moved, and there is no way to read back what an existing
      // alarm was set for.
      if (handle) await Notifications.cancelScheduledNotificationAsync(handle);
      await Notifications.scheduleNotificationAsync({
        // The reminder's own id, not a generated one. Android uses this as
        // the notification's tag, and the server sends its push under the
        // same tag — so a reminder that both rings locally and arrives over
        // the network replaces itself rather than appearing twice.
        identifier: reminder.id,
        content: {
          title: reminder.title || "Reminder",
          // `due_label` is the server's own phrasing of the time — "Today at
          // 5:30 PM" — which is worth repeating on the lock screen, where
          // the notification may be read hours after it arrived.
          body: reminder.due_label || "Tap to open Tok-Tok.",
          sound: "default",
          data: { [REMINDER_ID]: reminder.id },
        },
        trigger: {
          type: Notifications.SchedulableTriggerInputTypes.DATE,
          date: new Date(reminder.due_at),
          channelId: CHANNELS.reminder,
        },
      });
    }),
  );

  return wanted.length;
}

/** Drop every alarm. Used on sign-out: they are the departing user's. */
export async function clear(): Promise<void> {
  await Notifications.cancelAllScheduledNotificationsAsync();
}

/**
 * Fetch the current reminders and make the alarms match them.
 *
 * For the callers that know something changed but do not have the list — a
 * `reminder:changed` from another device, say. The reminders screen calls
 * `sync` directly with the list it already loaded, so this costs a request
 * only when there is no cheaper way to be correct.
 *
 * Failures are swallowed on purpose. This runs in the background, off the
 * back of a socket event nobody asked for, and an alarm that is briefly
 * stale is not worth an error in front of somebody.
 */
export async function resync(): Promise<void> {
  try {
    const result = await api.GET("/v1/reminders", {
      params: { query: { timezone: deviceZone() } },
    });
    if (result.error || !result.data) return;
    await sync([
      ...(result.data.today as Reminder[]),
      ...(result.data.upcoming as Reminder[]),
    ]);
  } catch {
    // Offline, or signed out. Either way the next list load repairs it.
  }
}
