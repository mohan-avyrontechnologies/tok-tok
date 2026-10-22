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

import * as ringer from "alarm-ringer";
import * as Notifications from "expo-notifications";
import { Platform } from "react-native";

import {
  ANNOUNCEMENT_LANGUAGES,
  ANNOUNCING,
  categoryLabel,
  clipName,
} from "@toktok/contracts";

import {
  IDLE,
  planRinger,
  reduceDrained,
  reduceRinger,
  type RingerEffect,
  type RingerPlan,
  type RingerState,
  type SeenOutcomes,
} from "./alarm-ringer-state";

import { jsAnnouncerActive } from "./announce";
import { formatTime } from "./chat";
import { ringDurationMs } from "./playback";
import { playback } from "./playback-store";
import { api } from "./api";
import type { Reminder } from "./reminders";
import { aroundSystemUi } from './system-ui';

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
 * Buttons on the notification itself, so the common answer costs no app launch.
 *
 * "Done" and "Snooze" are the entire interaction most reminders get. Making
 * them require opening the app, finding the row and tapping it is how a
 * reminder becomes a thing people swipe away and then forget — the action it
 * was asking for is three taps further on than the dismissal.
 *
 * Both are `opensAppToForeground: false`: answering a reminder from the shade
 * should not drag the person into a screen they did not ask for. The handler
 * in `respondToActions` runs without any UI, which is also why it has to do
 * its own error handling — there is nowhere to show a failure.
 *
 * The id is versioned for the same reason the channels are. A category is
 * registered per install and a phone that saw an earlier set of actions keeps
 * them; a new id is the only way to ship a change.
 */
export const CATEGORIES = {
  reminder: "reminder-actions-v1",
  // Obligations get their own, carrying the same two buttons. A separate id
  // rather than a shared one because the handler has to know which API to
  // call — completing a reminder and completing an obligation are different
  // endpoints on different tables — and the action identifiers alone cannot
  // say which.
  obligation: "obligation-actions-v1",
} as const;

/** What the action identifiers mean. Read back off the response. */
export const ACTIONS = { done: "done", snooze: "snooze" } as const;

/**
 * How long "Snooze" moves a reminder by, in minutes.
 *
 * Mirrored in Kotlin as `DEFAULT_SNOOZE_MINUTES` in `AlarmRingerService.kt`,
 * which has to know it independently: Snooze is pressed on a notification
 * with the app usually killed, and the service re-arms the next alarm itself
 * so that snoozing works offline with no JavaScript. The two numbers must
 * agree or the phone and the server disagree about when it rings next.
 * `__tests__/alarm-actions.test.ts` pins this one to 10.
 */
export const SNOOZE_MINUTES = 10;

/**
 * Whether this build rings alarms itself, decided once.
 *
 * Cached because it cannot change while the process lives — a native module
 * does not appear mid-session — and because `sync` would otherwise ask the
 * bridge three questions per reminder.
 *
 * See `alarm-ringer-state.ts` for what the two modes mean and why exact
 * alarms deliberately do not decide between them.
 */
let plan: RingerPlan | null = null;

function ringerPlan(): RingerPlan {
  plan ??= planRinger({
    platform: Platform.OS,
    moduleAvailable: ringer.isAvailable(),
    exactAlarms: ringer.canScheduleExactAlarms(),
  });
  return plan;
}

/**
 * True when the foreground service owns the sound.
 *
 * Exported for the screens that explain the difference: under `native` a
 * reminder rings until it is dealt with and stops on Done, Snooze or the
 * power button, and under the fallback it rings for the length of the file
 * and cannot be stopped at all.
 */
export function ringsNatively(): boolean {
  return ringerPlan().mode === "native";
}

/**
 * True only when this phone will both ring natively *and* ring on time.
 *
 * The stricter of the two questions, and the one the server is told — see
 * `rings_natively` in `push.ts`. `ringsNatively` is about which code path
 * makes the sound; this is about whether it is safe for the server to stop
 * sending a sound of its own.
 *
 * Exact alarms are the difference. Denied, `AlarmManager` silently downgrades
 * to an inexact alarm that Doze defers until the screen next comes on, so the
 * local ringer may be minutes late or not ring at all — and a silent push
 * beside it would leave nothing to hear. Keeping the sounding push in that
 * case means a reminder that rings the way it did before, which is the right
 * failure.
 */
export function ringsExactly(): boolean {
  const current = ringerPlan();
  return current.mode === "native" && ringer.canScheduleExactAlarms();
}

/** What `planRinger` had to say, for a log line at startup. */
export function ringerWarnings(): string[] {
  return ringerPlan().warnings;
}

/**
 * What this device believes is ringing, and which presses it has acted on.
 *
 * Module-level rather than React state because the presses arrive from
 * outside React entirely — a notification action handled by a service, read
 * back on the next launch. `seen` is what stops one press becoming two API
 * calls when it arrives both live and through the drained queue.
 */
let ringerState: RingerState = IDLE;
let seenOutcomes: SeenOutcomes = new Set();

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
  reminder: "reminders-v3",
  // The same notification without a sound, for a phone that rings its own
  // alarms. Named by `REMINDER_SILENT_CHANNEL` in the reminder sweep, which
  // addresses it per device from `Device.rings_natively`.
  //
  // Why this exists: the sweep pushes every due reminder, because the push is
  // the backstop for one this phone never synced. On `reminders-v3` that push
  // carries sixty seconds of alarm played by the *system*, which the app holds
  // no handle on — so it ran on top of the service's looping alarm, and Done
  // silenced only the half the app owned. The reminder appeared to stop after
  // a fixed time instead of ringing until it was dealt with, which was exactly
  // backwards.
  //
  // A second id rather than quietening the first, for the usual reason:
  // `reminders-v3` froze sounding on every phone that already has it.
  reminderSilent: "reminders-silent-v1",
  // Where an announcement lands on a phone that reads it aloud itself.
  //
  // One channel where the sounding path needs eighteen: those ids *are* the
  // clip names, because a channel's sound freezes at creation and so the id
  // has to change when the category or the language does. Silence has no
  // language.
  //
  // Named by `ANNOUNCE_SILENT_CHANNEL` in the push task, addressed per device
  // from `Device.speaks_natively`, and read by `AnnounceSpeakerService` —
  // which checks whether the person has switched it off before saying
  // anything, because switching it off is how they say no to exactly this.
  announceSilent: "announce-silent-v1",
  // Half a second of chime, for a phone that reads the whole line aloud.
  //
  // This replaces the spoken clip on exactly those phones, and it exists
  // because sending both played both: a bundled male clip saying "you got a
  // work message" over the live female voice saying the actual sentence. Two
  // people talking at once reads as a bug even when both halves work.
  //
  // Dropping the clip outright was the wrong fix and was tried — the clip is
  // the only part that cannot fail, because the system plays a channel's
  // sound whether or not any of this app can run. So the guarantee becomes a
  // tone: the chime says *something arrived for you*, the voice that follows
  // says what, and if the speech never runs the chime has already played.
  //
  // One channel rather than eighteen. A tone has no language and no category,
  // which is the whole difference from the clips — and is why this does not
  // need a `-v2` every time the wording changes.
  //
  // Named by `ANNOUNCE_CHIME_CHANNEL` in the worker's push task.
  announceChime: "announce-chime-v1",
  message: "messages",
  // The same notifications for a phone that has asked to keep message text
  // off its lock screen — the app lock's notification option. A separate
  // channel rather than a setting on the existing one, because Android
  // freezes a channel's visibility at creation and the only way to ship
  // different settings is a different id. Named by `PRIVATE_MESSAGE_CHANNEL`
  // in the worker's push task, which decides per device which to address.
  privateMessage: "messages-private-v1",
  // Obligations: a notch below reminders, deliberately. A reminder is a
  // moment somebody asked to be interrupted at; an obligation nudge is the
  // assistant forming an opinion about their work. Giving both MAX importance
  // and the alarm stream is how an assistant becomes the thing people switch
  // off — so this is HIGH, on the notification stream, like a message.
  //
  // Named by `OBLIGATION_CHANNEL` in the worker's obligation sweep. A channel
  // the device has never created falls back to a silent default, which is
  // what this entry exists to prevent.
  obligation: "obligations-v1",
} as const;

/**
 * The settings entry all eighteen announcement channels live under, so a
 * person sees one line rather than eighteen.
 */
const ANNOUNCE_GROUP = "announcements";

/**
 * "messages", for the channel names — the only word the labels need that
 * the shared category vocabulary does not carry.
 *
 * Here rather than in the contracts package because nothing else wants it:
 * it exists to finish an Android channel name and reads as a label in a
 * settings list, not as product copy.
 */
function messageWord(language: string): string {
  switch (language) {
    case "hi-IN":
      return "मैसेज";
    case "te-IN":
      return "సందేశాలు";
    default:
      return "messages";
  }
}

/**
 * One channel per announcing category, each with its spoken clip as its
 * sound.
 *
 * This is the whole mechanism for "the phone says it while the app is
 * closed", and it is a channel rather than anything cleverer for a reason
 * worth stating. A data push to a killed Android app cannot reliably start
 * a process, play audio and finish before the system stops it; the
 * approaches that try are exactly what Doze and OEM task-killers exist to
 * prevent, and they work on a developer's phone and fail on a user's. A
 * notification sound is played by the system, so it plays whether or not
 * the app can run.
 *
 * What it costs: the clip was recorded before the message existed, so it
 * cannot contain either name. A closed phone says "you got a meeting
 * message"; an open one speaks the full line with their name. The
 * alternative is synthesising and downloading audio per message per
 * recipient for a notification that is usually never heard.
 *
 * Old channels are not deleted. Deleting one somebody has customised throws
 * their choice away, and a channel nobody is sent on is inert.
 *
 * ## Every language, not the current one
 *
 * This used to take a language and create six channels. It was called in
 * exactly one place — `prepare`, from `push.register` — with no argument, so
 * it used the default, so every build that has ever shipped created English
 * channels and nothing else. A comment two screens down claimed the profile
 * screen called it again on a language change. Nothing did.
 *
 * The result was total and silent. The server reads the recipient's language
 * out of their row and names `announce_meeting_te_in`; the phone had created
 * `announce_meeting_en_in`; Android does not complain about a channel id it
 * has never seen — it falls back to a silent default. So an announcement to
 * anybody reading Tok-Tok in Hindi or Telugu arrived as a notification with
 * no sound and no spoken line, indistinguishable from the feature being off.
 *
 * Taking the language as an argument was the mistake, not the missing
 * caller. The language lives in a row on the server, it can change from the
 * web with this phone closed, and the announcement that follows that change
 * is precisely the one that must not be silent. A phone cannot be told in
 * time, so it should not need telling: it creates every channel the server
 * is capable of naming, and the two can no longer disagree.
 *
 * Eighteen channels is more than somebody wants to scroll past in their
 * notification settings, so they go in a group — one "Spoken announcements"
 * entry that opens into the categories, and each channel is named in its own
 * language, which is also how a person tells the three sets apart.
 */
export async function prepareAnnouncementChannels(): Promise<void> {
  await Notifications.setNotificationChannelGroupAsync(ANNOUNCE_GROUP, {
    name: "Spoken announcements",
    description:
      "Tok-Tok says what kind of message arrived, so you can leave your phone " +
      "face down. One entry per kind of message, per language.",
  }).catch(() => {
    // Grouping is cosmetic. A channel whose group does not exist is still
    // created and still works; it just sits at the top level.
  });

  // The silent one, for a phone that reads the line aloud itself. Created
  // unconditionally rather than only when an engine is present, for the same
  // reason as the silent reminder channel: the server picks the channel from
  // the capability this device last reported, and the two can disagree for
  // one push — a build installed between a registration and a send, or a
  // voice downloaded mid-session. A channel the device has not created falls
  // back to a silent default, which looks like push being broken.
  //
  // In the same group as the eighteen, because a person looking for "stop
  // announcing things" should find one place with everything in it.
  await Notifications.setNotificationChannelAsync(CHANNELS.announceSilent, {
    name: "Announcements (app reads them)",
    groupId: ANNOUNCE_GROUP,
    importance: Notifications.AndroidImportance.HIGH,
    // The line this channel exists for. The service owns the sound, because
    // it is the only thing that can say the name.
    sound: null,
    vibrationPattern: [0, 250],
    lockscreenVisibility: Notifications.AndroidNotificationVisibility.PRIVATE,
    // Deliberately false, and the speaker checks Do Not Disturb itself —
    // losing the channel's sound means losing the system's handling of it,
    // so `mayMakeSound` has to ask the same questions by hand.
    bypassDnd: false,
  }).catch(() => {
    // Same tolerance as the eighteen below: a channel that fails to be
    // created costs this one announcement its sound, not the notification.
  });

  // The chime, for a phone that speaks the line itself.
  //
  // Created unconditionally, like the silent one above and for the same
  // reason: the server addresses a channel from the capability this device
  // last reported, and the two can disagree for exactly one push. A channel
  // the device has not created falls back to a silent default, which is
  // indistinguishable from push being broken.
  await Notifications.setNotificationChannelAsync(CHANNELS.announceChime, {
    name: "Announcements (chime, then spoken)",
    groupId: ANNOUNCE_GROUP,
    importance: Notifications.AndroidImportance.HIGH,
    // Generated by `scripts/generate_chime.py` and copied into `res/raw` by
    // the `expo-notifications` plugin, like the eighteen clips. A name the
    // build does not contain falls back to the default notification tone —
    // which is still audible, and still arrives before the spoken line, so
    // the guarantee this channel exists for survives even then.
    sound: "announce_chime.wav",
    vibrationPattern: [0, 250],
    lockscreenVisibility: Notifications.AndroidNotificationVisibility.PRIVATE,
    // Deliberately false, like every other channel here. Do Not Disturb is
    // somebody saying they do not want to be interrupted, and a feature that
    // reads work messages out loud is the last one that should overrule it.
    bypassDnd: false,
  }).catch(() => {
    // Costs this announcement its chime, not the notification.
  });

  for (const language of ANNOUNCEMENT_LANGUAGES) {
    for (const category of ANNOUNCING) {
      const id = clipName(category, language);
      await Notifications.setNotificationChannelAsync(id, {
        // Named in the language it speaks, which is what makes three sets of
        // the same six categories tellable apart in a settings list.
        name: `${categoryLabel(category, language)} ${messageWord(language)}`,
        groupId: ANNOUNCE_GROUP,
        importance: Notifications.AndroidImportance.HIGH,
        // The bundled clip, by resource name — copied into `res/raw` by the
        // `expo-notifications` plugin's `sounds` list in app.config.ts. A
        // name the build does not contain falls back to the default
        // notification sound, which is the right failure: a notification
        // that arrives with the wrong noise beats one that does not arrive.
        sound: `${id}.wav`,
        vibrationPattern: [0, 250],
        lockscreenVisibility: Notifications.AndroidNotificationVisibility.PRIVATE,
        // Deliberately false. Do Not Disturb is the person saying they do not
        // want to be interrupted, and a feature that announces work messages
        // out loud is the last one that should overrule it.
        bypassDnd: false,
      }).catch(() => {
        // A channel that could not be created means announcements arrive on
        // the default channel instead: still delivered, just not spoken.
      });
    }
  }
}

/** Channel ids this app used to create, deleted on sight. */
const RETIRED_CHANNELS = ["reminders", "reminders-v2"];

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
        // An alarm, not a ding. `"default"` resolved to the system
        // *notification* sound — a half-second chime — which played on the
        // alarm stream and was correctly reported as "it rings but it does
        // not sound like an alarm".
        //
        // Sixty seconds of it, and that length is the feature rather than a
        // detail: Android plays a channel's sound once, and `FLAG_INSISTENT`
        // — the flag that loops a sound until somebody dismisses it — is not
        // reachable through `expo-notifications`. So the file's own duration
        // *is* how long a reminder rings. See
        // `scripts/generate_alarm_sound.py`.
        //
        // The filename is deliberately unchanged, and so is this channel's
        // id, even though the file behind it is now a different recording.
        // `SoundResolver.resolve` in `expo-notifications` builds the channel
        // URI out of the resource *name* —
        // `android.resource://<pkg>/raw/reminder_alarm` — not the numeric
        // resource id, so a phone whose channel was frozen with the thirty
        // second file resolves that same name against the new build and gets
        // the sixty second one. A new id would have worked too and would
        // have thrown away every per-channel choice those people have made,
        // for nothing.
        //
        // ## What this cannot do, and what it would take
        //
        // It cannot stop. Not on Done, not on Snooze, not when the screen is
        // locked — a channel sound is played by the system's own player and
        // the app is never handed a reference to it. `dismissNotificationAsync`
        // does not stop it, cancelling the notification does not stop it, and
        // setting `sound: null` on this channel later does nothing because
        // Android froze it at creation. Once it starts, sixty seconds happen.
        //
        // This is why the sound is the channel's rather than the app's.
        // Owning playback — `expo-audio` on the alarm stream, stopped by the
        // action handler — would make Done and Snooze work and would make the
        // common case silent: a reminder that fires while the app is killed
        // has no JavaScript running to start a player, which is the whole
        // reason this mechanism was chosen (see the module docstring in
        // `announce.ts` for the same trade on the announcement side). Trading
        // "rings every time, stops only when it is finished" for "stops
        // nicely, rings only when the app happens to be alive" is a worse
        // alarm, so it has not been done.
        //
        // Doing it properly is a native module, and the shape is known: a
        // foreground service holding a `MediaPlayer` on `STREAM_ALARM`,
        // started by a `BroadcastReceiver` on an exact alarm so it does not
        // need the JS runtime, a full-screen intent so it shows over the lock
        // screen, Done/Snooze as service actions, and a receiver for
        // `ACTION_SCREEN_OFF` to get the power-button behaviour every real
        // alarm clock has. That is what `FLAG_INSISTENT` and looping come
        // with for free, and none of it is reachable from here.
        sound: "reminder_alarm.wav",
        // Long, insistent, and repeated enough to cover the sound. A
        // four-pulse pattern against a half-second ding was a buzz; against
        // a minute of alarm it should feel like one thing.
        vibrationPattern: [0, 600, 400, 600, 400, 600, 400, 600],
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

      // The silent twin of the channel above, for the pushed copy of a
      // reminder this phone is already going to ring itself.
      //
      // Created unconditionally rather than only in native mode, and that is
      // deliberate: the server decides which channel to address from the
      // capability this device last reported, and the two can disagree for
      // one push — a build installed between a registration and a sweep, or
      // the exact-alarm permission granted mid-session. A channel the device
      // has not created falls back to a silent default, which looks like push
      // being broken. Creating it costs one entry in a settings group nobody
      // visits and removes that race entirely.
      //
      // Everything except the sound matches `reminders-v3`: MAX importance so
      // it is still a heads-up banner, visible on the lock screen, and
      // vibrating — because the vibration is the part the service does *not*
      // own when the pushed copy arrives first.
      await Notifications.setNotificationChannelAsync(CHANNELS.reminderSilent, {
        name: "Reminders (app rings)",
        importance: Notifications.AndroidImportance.MAX,
        // The line this channel exists for.
        sound: null,
        vibrationPattern: [0, 600, 400, 600],
        enableVibrate: true,
        lockscreenVisibility:
          Notifications.AndroidNotificationVisibility.PUBLIC,
        bypassDnd: false,
      });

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

      // Created unconditionally, like every other channel. A channel the
      // device has never created falls back to a silent default, and this
      // one is addressed by the server the moment somebody turns the option
      // on — which may be before this code next runs.
      await Notifications.setNotificationChannelAsync(CHANNELS.privateMessage, {
        name: "Messages (private)",
        importance: Notifications.AndroidImportance.HIGH,
        sound: "default",
        vibrationPattern: [0, 250],
        // SECRET, and the choice is forced. The ordinary `messages` channel
        // is already PRIVATE, and PRIVATE defers to the phone's own
        // "sensitive notifications" setting — so a channel that merely
        // repeated it would change nothing for most people, which is the
        // worst possible outcome for a privacy toggle. SECRET keeps the
        // notification off a secure lock screen outright, sender included.
        //
        // The cost is stated on the settings screen rather than hidden
        // here: nothing shows until the phone is unlocked.
        lockscreenVisibility: Notifications.AndroidNotificationVisibility.SECRET,
        bypassDnd: false,
      });

      await Notifications.setNotificationChannelAsync(CHANNELS.obligation, {
        // "Commitments" rather than "Obligations": this string appears in the
        // person's own notification settings, and one of those two words is
        // what people actually call it.
        name: "Commitments",
        importance: Notifications.AndroidImportance.HIGH,
        sound: "default",
        vibrationPattern: [0, 250],
        // PRIVATE, like messages: the task came out of somebody's
        // conversation and a lock screen is not the place for it.
        lockscreenVisibility:
          Notifications.AndroidNotificationVisibility.PRIVATE,
        bypassDnd: false,
      });

      // Every language, not this person's. See
      // `prepareAnnouncementChannels`: their language lives on the server,
      // can change from the web with this phone closed, and the
      // announcement that follows that change is the one that must not be
      // silent.
      await prepareAnnouncementChannels();
    }

    // Registered on every platform, not just Android: the category is what
    // puts the buttons on the notification, and it has to exist before the
    // first notification naming it is scheduled or the actions silently do
    // not appear. Cheap, idempotent, and the only place it can go.
    //
    // try/catch rather than `.catch()` on the promise, because the call can
    // fail two different ways and only one of them produces a promise. Where
    // the function is absent entirely — an older SDK, a narrower test double —
    // invoking it throws synchronously, which a rejection handler never sees.
    // The result either way is a reminder that rings without buttons, and
    // refusing to prepare notifications at all over that would trade the
    // whole feature for one of its conveniences.
    const actions = [
      {
        identifier: ACTIONS.done,
        buttonTitle: "Done",
        // The whole point: answering from the shade. Dragging somebody into
        // the app to confirm what they already told us would make the button
        // slower than not having one.
        options: { opensAppToForeground: false },
      },
      {
        identifier: ACTIONS.snooze,
        buttonTitle: `Snooze ${SNOOZE_MINUTES}m`,
        options: { opensAppToForeground: false },
      },
    ];

    try {
      await Notifications.setNotificationCategoryAsync(CATEGORIES.reminder, [
        {
          identifier: ACTIONS.done,
          buttonTitle: "Done",
          // The whole point: answering from the shade. Dragging somebody into
          // the app to confirm what they already told us would make the button
          // slower than not having one.
          options: { opensAppToForeground: false },
        },
        {
          identifier: ACTIONS.snooze,
          buttonTitle: `Snooze ${SNOOZE_MINUTES}m`,
          options: { opensAppToForeground: false },
        },
      ]);
      // The same two buttons for an obligation. Its own category because the
      // handler reads the category to decide which API to call.
      await Notifications.setNotificationCategoryAsync(CATEGORIES.obligation, actions);
    } catch {
      // Rings without buttons. See above.
    }

    const existing = await Notifications.getPermissionsAsync();
    // Asking again when it has already been refused shows nothing and
    // returns the refusal, so this is cheap rather than annoying.
    const granted =
      existing.granted ||
      (await aroundSystemUi(
        () => Notifications.requestPermissionsAsync(),
        'notification-permission',
      )).granted;
    return granted;
  })();
  return ready;
}

/**
 * Read the channels back and say what the system actually holds.
 *
 * Every notification setting on Android is write-only in practice. The app
 * asks for a channel with HIGH importance and the default sound; the system
 * may hand back something else, and from then on it ignores every further
 * request — a channel's settings freeze at creation, and the frozen copy is
 * what decides whether a phone makes a noise. Nothing reports the
 * difference. A notification that arrives mute looks exactly like one on a
 * channel configured in silence, which looks exactly like a notification
 * that was never sent.
 *
 * That ambiguity cost a day of guessing on a silent typed message. The
 * payload was right, the channel code was right, and neither could be
 * confirmed from outside. So this logs what the system has, next to what
 * was asked for, on the one occasion anybody will be reading — a device log
 * with the app starting.
 *
 * Diagnostic only, deliberately. It changes nothing: a channel that is
 * wrong cannot be corrected, only replaced under a new id, and that is a
 * decision for a person reading this output rather than something to do
 * behind their back on launch.
 */
export async function reportChannels(): Promise<void> {
  if (Platform.OS !== "android") return;

  // Which of the two ringing arrangements this build ended up with, said out
  // loud at startup. The difference is invisible until a reminder is due and
  // then decides whether Done stops the noise, so a log line that names it
  // is the difference between diagnosing this in a minute and in an evening.
  const current = ringerPlan();
  // eslint-disable-next-line no-console
  console.log(
    `[alarms] ringing ${current.mode}` +
      (current.mode === "native" ? "" : " (sound cannot be stopped early)"),
  );
  for (const warning of current.warnings) {
    // eslint-disable-next-line no-console
    console.warn(`[alarms] ${warning}`);
  }

  try {
    const existing = await Notifications.getNotificationChannelsAsync();
    const byId = new Map(existing.map((channel) => [channel.id, channel]));

    // The ids the server puts in a push payload. A channel it names that is
    // not here is the whole failure mode: Android does not complain, it
    // quietly builds the notification somewhere else.
    const expected = [
      CHANNELS.reminder,
      CHANNELS.message,
      CHANNELS.obligation,
      ...ANNOUNCEMENT_LANGUAGES.flatMap((language) =>
        ANNOUNCING.map((category) => clipName(category, language)),
      ),
    ];

    const missing = expected.filter((id) => !byId.has(id));
    if (missing.length > 0) {
      console.warn(
        `[channels] the server can name ${missing.length} channel(s) this phone ` +
          `does not have: ${missing.join(", ")}. A push naming one of these ` +
          "arrives on a fallback channel, which is how a notification turns up " +
          "silent with nothing to say why.",
      );
    }

    // `sound` reads back as 'default' | 'custom' | null — null is a channel
    // that will never make a noise however loud the phone is.
    for (const id of expected) {
      const channel = byId.get(id);
      if (!channel) continue;
      console.log(
        `[channels] ${id}: importance=${channel.importance} sound=${channel.sound} ` +
          `vibrate=${channel.enableVibrate} bypassDnd=${channel.bypassDnd}`,
      );
    }

    // Anything else the app has accumulated, named so a stale channel from
    // an older build is visible rather than inferred.
    const strangers = existing
      .map((channel) => channel.id)
      .filter((id) => !expected.includes(id));
    if (strangers.length > 0) {
      console.log(`[channels] also present: ${strangers.join(", ")}`);
    }
  } catch (error) {
    console.warn("[channels] cannot read them back:", error);
  }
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
    handleNotification: async (notification) => {
      const data = (notification.request.content.data ?? {}) as Record<string, unknown>;

      // One sound per announcement, not two.
      //
      // An announcement arrives on a channel whose sound *is* the bundled
      // clip, and with the app in the foreground the app reads the same line
      // aloud — with the name in it, which is the half worth hearing. Both
      // happening means the sentence twice over itself, a word apart.
      //
      // So the clip stands down, but only when something is certain to
      // replace it: `jsAnnouncerActive` is true only once the engine has
      // confirmed it has a voice for this person's language. No voice, no
      // muting — the clip keeps the sound, and the app says nothing.
      const announcement = data["announce"] === "1" || data["announce"] === 1;
      const spokenHere = announcement && jsAnnouncerActive();

      return {
        shouldShowBanner: true,
        shouldShowList: true,
        // The default is to stay silent in the foreground, on the reasoning
        // that the app can present the news itself. For a reminder that
        // reasoning is wrong — the point is to interrupt — so this is true
        // for everything except the one case the app is about to voice.
        shouldPlaySound: !spokenHere,
        shouldSetBadge: false,
      };
    },
  });
}

/**
 * Marks an alarm this phone set before the server had heard of it.
 *
 * The prefix is how `sync` tells the two apart. A server-backed alarm is
 * keyed on the reminder's own id and is cancelled the moment the server
 * stops listing it — correct, and fatal for an optimistic one, which the
 * server has never listed and never will if the request that was meant to
 * create it died.
 */
const LOCAL_PREFIX = "local:";

/** When a local alarm is for, so a later sync can recognise its twin. */
const LOCAL_DUE = "localDueAt";

/**
 * How close two times must be to count as the same reminder.
 *
 * The server rounds nothing, but a reminder created from a spoken phrase
 * gets its `due_at` from the server's own parse, which can differ from the
 * phone's preview by a second or two. Two seconds is wide enough to match
 * the same intention and far too narrow to match a different reminder.
 */
const SAME_MOMENT_MS = 2_000;

/**
 * Ring at this time whatever the server says.
 *
 * Set *before* the reminder is sent, which is the whole point: the request
 * may hang against a sleeping instance, the app may be backgrounded, the
 * write may be lost — and the phone still rings, because the alarm was
 * never waiting on any of that.
 *
 * Returns the handle to stand it down with. The caller does that as soon
 * as the server confirms, because from then on `sync` owns the alarm and
 * two alarms for one reminder is two notifications.
 */
export async function scheduleLocally(title: string, dueAt: string): Promise<string | null> {
  if (!(await prepare())) return null;

  const when = new Date(dueAt);
  // A time already past either fires at once or is dropped, depending on
  // the platform. Neither is what anybody asked for.
  if (!Number.isFinite(when.getTime()) || when.getTime() <= Date.now()) return null;

  const identifier = `${LOCAL_PREFIX}${when.getTime()}`;

  if (ringsNatively()) {
    // The id carries the prefix through to the native store, so
    // `localAlarms` can still pick these out from reminder-backed ones.
    try {
      await ringer.schedule(
        identifier,
        title || "Reminder",
        formatTime(when.toISOString()),
        when.getTime(),
        ringDurationMs(playback().ringMinutes),
      );
      return identifier;
    } catch {
      return null;
    }
  }

  try {
    await Notifications.scheduleNotificationAsync({
      identifier,
      content: {
        title: title || "Reminder",
        // No `due_label` to borrow — that is the server's phrasing and the
        // server has not answered. The phone's own formatting is used
        // instead, and is replaced by the server's wording if the sync
        // later succeeds.
        body: formatTime(when.toISOString()),
        // On Android 8+ the channel decides the sound and this is ignored;
        // named anyway so the two cannot describe different alarms, and so
        // an older device still rings properly.
        sound: "reminder_alarm.wav",
        // Stays in the shade until Done or Snooze. A swipe is easy to do
        // half-asleep and afterwards indistinguishable from never having
        // been reminded at all.
        sticky: true,
        autoDismiss: false,
        data: { [LOCAL_DUE]: when.getTime() },
        categoryIdentifier: CATEGORIES.reminder,
      },
      trigger: {
        type: Notifications.SchedulableTriggerInputTypes.DATE,
        date: when,
        channelId: CHANNELS.reminder,
      },
    });
    return identifier;
  } catch {
    // No permission, or the platform refused. The server call is still
    // going out; this was the belt, not the braces.
    return null;
  }
}

/** Stand down a local alarm, once the server has taken responsibility. */
export async function forgetLocal(identifier: string | null): Promise<void> {
  if (!identifier) return;
  await cancelHandle(identifier);
}

/**
 * Cancel one alarm, whichever mechanism is holding it.
 *
 * The handles are deliberately the same strings in both modes — a reminder
 * id, or `local:<time>` — so nothing above this line has to know which.
 */
async function cancelHandle(handle: string): Promise<void> {
  try {
    if (ringsNatively()) {
      await ringer.cancel(handle);
      return;
    }
    await Notifications.cancelScheduledNotificationAsync(handle);
  } catch {
    // Already fired, or already gone.
  }
}

/** Every optimistic alarm currently set, by the moment it is set for. */
async function localAlarms(): Promise<Map<number, string>> {
  const mine = new Map<number, string>();

  if (ringsNatively()) {
    for (const alarm of await ringer.scheduled()) {
      if (!alarm.reminderId.startsWith(LOCAL_PREFIX)) continue;
      mine.set(alarm.atMs, alarm.reminderId);
    }
    return mine;
  }

  const all = await Notifications.getAllScheduledNotificationsAsync();
  for (const item of all) {
    const due = item.content.data?.[LOCAL_DUE];
    if (typeof due === "number") mine.set(due, item.identifier);
  }
  return mine;
}

/** Everything currently scheduled by us, keyed by reminder. */
async function scheduled(): Promise<Map<string, string>> {
  const mine = new Map<string, string>();

  if (ringsNatively()) {
    for (const alarm of await ringer.scheduled()) {
      // The optimistic ones are excluded for the same reason as below: they
      // carry no reminder id, and `sync` must not cancel them for not being
      // in a list the server has never had a chance to include them in.
      if (alarm.reminderId.startsWith(LOCAL_PREFIX)) continue;
      mine.set(alarm.reminderId, alarm.reminderId);
    }
    return mine;
  }

  const all = await Notifications.getAllScheduledNotificationsAsync();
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

  // Optimistic alarms are not in `existing` — they carry no reminder id,
  // because when they were set there was none. They therefore survive the
  // cancellation below, which is the entire reason they exist: the server
  // has never listed them and may never do so.
  //
  // What is cleared here is the ones it *has* caught up with. A reminder
  // whose creation succeeded after the app stopped waiting for it appears
  // in this list for the first time, and its optimistic twin would ring
  // beside it. Matched on the moment rather than the title, because the
  // server re-parses a spoken phrase and may word it differently; the
  // time is the thing both agree on.
  const locals = await localAlarms();
  if (locals.size > 0) {
    await Promise.all(
      wanted.flatMap((reminder) => {
        const at = new Date(reminder.due_at).getTime();
        return [...locals.entries()]
          .filter(([when]) => Math.abs(when - at) <= SAME_MOMENT_MS)
          .map(([, handle]) => cancelHandle(handle));
      }),
    );
  }

  // Anything we scheduled that is no longer wanted — completed, cancelled,
  // snoozed to a new time, or deleted on another device.
  await Promise.all(
    [...existing.entries()]
      .filter(([reminderId]) => !wantedIds.has(reminderId))
      .map(([, handle]) => cancelHandle(handle)),
  );

  if (ringsNatively()) {
    await Promise.all(
      wanted.map(async (reminder) => {
        // Rescheduled unconditionally, as below: `AlarmManager` replaces an
        // alarm with the same intent, and the time may have moved.
        try {
          await ringer.schedule(
            reminder.id,
            reminder.title || "Reminder",
            reminder.due_label || "Tap to open Tok-Tok.",
            new Date(reminder.due_at).getTime(),
            // Read per sync rather than per alarm, so changing the setting
            // takes effect on the next foreground — which is when `resync`
            // runs anyway — without needing to walk every armed alarm.
            ringDurationMs(playback().ringMinutes),
          );
        } catch {
          // `dueForAlarm` has already dropped anything in the past, so this
          // is a platform refusal rather than a bad time. One reminder
          // without an alarm is better than a sync that stops here and
          // leaves the rest unset.
        }
      }),
    );
    return wanted.length;
  }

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
        // On Android 8+ the channel decides the sound and this is ignored;
          // named anyway so the two cannot describe different alarms, and so
          // an older device still rings properly.
          sound: "reminder_alarm.wav",
          // Stays in the shade until Done or Snooze. A swipe is easy to do
          // half-asleep and afterwards indistinguishable from never having
          // been reminded at all.
          sticky: true,
          autoDismiss: false,
          data: { [REMINDER_ID]: reminder.id },
          // Puts Done and Snooze on the notification. Named rather than
          // inlined so the server's push payload can claim the same category
          // and the two paths offer the same two buttons — see `categoryId`
          // in the reminder sweep.
          categoryIdentifier: CATEGORIES.reminder,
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

/**
 * Tell the server about alarms somebody dealt with while nothing was running.
 *
 * **This is the call that makes Done and Snooze mean anything** under the
 * native ringer, and it is easy to miss because nothing fails without it.
 * Both buttons live on a notification posted by a foreground service, and a
 * reminder at 7am rings on a phone whose app has been killed since midnight:
 * the press stops the sound, the service writes it down, the process ends.
 * No JavaScript ran. Without this drain the sound stops, the server is never
 * told, and the reminder is still open tomorrow — the alarm appearing to
 * work while quietly doing nothing.
 *
 * Called on launch and on every foreground, beside `resync`, which is the
 * same place and for the same reason.
 *
 * Failures are left in place rather than retried here: the queue is drained
 * by reading, so an effect whose request fails is lost — and that is the
 * cheaper mistake. The reminder stays open, which the list shows and
 * somebody can act on again. The alternative, keeping the press and
 * retrying, risks completing a reminder twice if the first request actually
 * landed.
 */
export async function drainRingerActions(): Promise<number> {
  if (!ringsNatively()) return 0;

  let pending;
  try {
    pending = await ringer.drainActions();
  } catch {
    return 0;
  }
  if (pending.length === 0) return 0;

  const step = reduceDrained(ringerState, pending, seenOutcomes);
  ringerState = step.state;
  seenOutcomes = step.seen;

  await perform(step.effects);
  return pending.length;
}

/**
 * Hear about an alarm ringing while the app is open.
 *
 * Only covers the case where this process happens to be alive when one goes
 * off, which is the minority — `drainRingerActions` is the path that always
 * works. Worth having so a reminder ringing with the app on screen is acted
 * on at once rather than on the next foreground.
 *
 * Returns an unsubscribe, and is wired up once by the signed-in shell.
 */
export function watchRinger(onRing?: (reminderId: string) => void): () => void {
  if (!ringsNatively()) return () => {};

  const subscription = ringer.addAlarmStateListener((event) => {
    const step =
      event.state === "ringing"
        ? reduceRinger(
            ringerState,
            { type: "ring", reminderId: event.reminderId, at: Date.now() },
            seenOutcomes,
          )
        : reduceRinger(
            ringerState,
            {
              type: "outcome",
              reminderId: event.reminderId,
              outcome: event.state,
              at: Date.now(),
            },
            seenOutcomes,
          );

    ringerState = step.state;
    seenOutcomes = step.seen;
    void perform(step.effects, onRing);
  });

  return () => subscription.remove();
}

/**
 * Carry out what the state machine decided.
 *
 * The machine returns effects rather than performing them, which is what
 * makes it testable without a phone; this is the half that needs one.
 */
async function perform(
  effects: readonly RingerEffect[],
  onRing?: (reminderId: string) => void,
): Promise<void> {
  for (const effect of effects) {
    try {
      switch (effect.type) {
        case "complete":
          await api.POST("/v1/reminders/{reminder_id}/complete", {
            params: { path: { reminder_id: effect.reminderId } },
          });
          break;
        case "snooze":
          // The phone has already re-armed itself natively — this is only
          // so the other devices agree about the new time.
          await api.POST("/v1/reminders/{reminder_id}/snooze", {
            params: { path: { reminder_id: effect.reminderId } },
            body: { minutes: SNOOZE_MINUTES },
          });
          break;
        case "present":
          onRing?.(effect.reminderId);
          break;
        case "resync":
          await resync();
          break;
      }
    } catch {
      // Offline, signed out, or the reminder is already gone. The row is
      // still in the list, which is the state somebody can act on again.
    }
  }
}

/**
 * Act on Done and Snooze pressed in the notification shade.
 *
 * Returns an unsubscribe, and is wired up once by the signed-in shell rather
 * than by a screen: the response arrives whether or not the reminders tab is
 * mounted, and that is the entire reason the buttons are worth having.
 *
 * Three things here are deliberate.
 *
 * **It reads the id off the notification, not off a route.** The action can
 * arrive with the app killed, in which case there is no navigation state and
 * no screen to carry a parameter — only the payload the notification was
 * scheduled with. `REMINDER_ID` is written by `sync` for local alarms and by
 * the server for pushed ones, under the same key for exactly this reason.
 *
 * **It resyncs afterwards rather than mutating a list.** Whatever is on
 * screen, if anything, is a screen this function cannot see. The server is the
 * source of truth for reminders and the cheapest correct move is to ask it
 * again — `reminder:changed` also arrives over the socket and does the same
 * thing, so the two are idempotent together.
 *
 * **Failures are swallowed.** `opensAppToForeground: false` means there is no
 * UI to report into. A reminder that failed to complete is still in the list,
 * which is the recoverable outcome; an unhandled rejection in a background
 * task is not.
 *
 * ## Still needed under the native ringer, for two paths it does not cover
 *
 * This handles buttons on notifications that `expo-notifications` posted,
 * which under the native ringer is no longer the local alarm — the service
 * posts its own and its buttons are service actions, collected by
 * `drainRingerActions`. What still arrives here is the server's push, which
 * is a separate mechanism from the local alarm and reaches a phone that
 * never scheduled anything for that reminder, and every notification in the
 * fallback mode. Both still need these two buttons to work.
 */
export function respondToActions(): () => void {
  const subscription = Notifications.addNotificationResponseReceivedListener(
    (response) => {
      const action = response.actionIdentifier;
      if (
        action !== ACTIONS.done &&
        action !== ACTIONS.snooze
      ) {
        // The default action: the person tapped the notification body rather
        // than a button, which means "open the app" and is somebody else's
        // job to route.
        return;
      }

      const data = response.notification.request.content.data as
        | Record<string, unknown>
        | undefined;

      // An obligation and a reminder wear the same two buttons and live in
      // different tables, so the payload is what says which endpoint to call.
      // Checked first: an obligation push carries no reminder id at all, and
      // falling through to the reminder branch would send a complete for an
      // id that does not exist there.
      const obligationId = data?.obligation_id;
      if (typeof obligationId === "string" && obligationId) {
        void (async () => {
          try {
            if (action === ACTIONS.done) {
              await api.POST("/v1/obligations/{obligation_id}/complete", {
                params: { path: { obligation_id: obligationId } },
              });
            } else {
              await api.POST("/v1/obligations/{obligation_id}/snooze", {
                params: { path: { obligation_id: obligationId } },
                body: { minutes: SNOOZE_MINUTES },
              });
            }
          } catch {
            // Nowhere to report it. The row is still in the list.
          }
        })();
        return;
      }

      // Two spellings, both in the wild. A local alarm writes `reminderId`
      // (see `REMINDER_ID`); the server's push payload writes `reminder_id`.
      // Reading either is cheaper than renaming one and breaking every
      // installed build that still sends the other.
      const reminderId = data?.[REMINDER_ID] ?? data?.reminder_id;
      if (typeof reminderId !== "string" || !reminderId) return;

      void (async () => {
        try {
          if (action === ACTIONS.done) {
            await api.POST("/v1/reminders/{reminder_id}/complete", {
              params: { path: { reminder_id: reminderId } },
            });
          } else {
            await api.POST("/v1/reminders/{reminder_id}/snooze", {
              params: { path: { reminder_id: reminderId } },
              body: { minutes: SNOOZE_MINUTES },
            });
          }
          // The alarm for this reminder has either gone away or moved. Either
          // way the schedule on this phone is now wrong until it is rebuilt.
          await resync();
        } catch {
          // Offline, signed out, or the reminder is already gone. The list
          // still holds it, which is the state somebody can act on again.
        }
      })();
    },
  );

  return () => subscription.remove();
}
