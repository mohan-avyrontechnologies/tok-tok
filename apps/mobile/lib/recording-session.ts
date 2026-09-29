/**
 * The two decisions a long recording gets wrong, kept away from React.
 *
 * Both exist because of the same event: the person starts recording a meeting,
 * puts the phone face down, and the screen locks for twenty minutes. Everything
 * about that is fine for the audio — a foreground service keeps the microphone
 * open — and quietly wrong for the JavaScript around it.
 *
 * ## How long it has been running
 *
 * The screen showed a duration counted by a `setInterval`, and the value that
 * interval produced was also what got sent to the server as `duration_ms`.
 * React Native throttles timers in the background and stops them outright once
 * the device sleeps, so a twenty-minute meeting arrived as however many
 * milliseconds had passed before the screen went dark.
 *
 * The fix is to stop counting and start subtracting: remember when it began and
 * ask the clock at the moment the answer is needed. A tick that never fired
 * then costs a stale label on screen for a quarter of a second, rather than a
 * wrong number in the database for ever.
 *
 * ## Whether it may run in the background at all
 *
 * `expo-audio` records in the background through a foreground service, and on
 * Android a foreground service must post a notification. If notifications are
 * denied, `prepareToRecordAsync` throws rather than degrading — so asking for
 * background recording without checking first turns a working
 * foreground-only recording into no recording at all.
 *
 * Which would be the wrong trade. Somebody who declined notifications still
 * wants to record a meeting; they just cannot be promised it survives the lock
 * screen. So the decision is made before the recorder is touched, and the
 * honest sentence is handed back with it.
 */

/** What the platform will and will not allow, and what to tell the person. */
export interface BackgroundPlan {
  /** Whether to ask `expo-audio` to keep recording once the app is hidden. */
  inBackground: boolean;
  /**
   * What to say when it cannot. `null` when there is nothing to warn about —
   * never a reassuring sentence, because the absence of a warning is already
   * the reassurance and two ways of saying "fine" is one too many.
   */
  warning: string | null;
}

const NO_NOTIFICATIONS =
  'Recording will stop if you leave the app, because notifications are turned ' +
  'off. Android needs one to keep the microphone open while the screen is locked.';

/**
 * Decide whether this recording may outlive the app being hidden.
 *
 * @param platform `Platform.OS`.
 * @param notificationsGranted Whether POST_NOTIFICATIONS is granted. Ignored
 *   on iOS, which gates background audio on a capability in the build rather
 *   than on a runtime permission — so passing `false` there must not withhold
 *   a thing iOS is perfectly willing to do.
 */
export function planBackgroundRecording({
  platform,
  notificationsGranted,
}: {
  platform: string;
  notificationsGranted: boolean;
}): BackgroundPlan {
  if (platform !== 'android') return { inBackground: true, warning: null };
  if (notificationsGranted) return { inBackground: true, warning: null };
  return { inBackground: false, warning: NO_NOTIFICATIONS };
}

/**
 * How long a recording started at `startedAt` has been running.
 *
 * Derived from the wall clock rather than accumulated from ticks, so a gap in
 * which no timer fired — the screen locked, the app was swapped out, the device
 * slept — costs nothing.
 *
 * Clamped at zero because `Date.now()` is not monotonic: a phone that corrects
 * its clock from the network mid-recording can put `now` behind `startedAt`,
 * and a negative duration would fail the server's `size_bytes`-style guards
 * with a message about the recording being empty when it is nothing of the
 * kind.
 */
export function elapsedMs(startedAt: number, now: number): number {
  return Math.max(0, now - startedAt);
}

/**
 * Whether the microphone has stopped delivering anything.
 *
 * Android lets exactly one ordinary app capture audio at a time, and the app
 * that loses **receives silence rather than an error**. So an incoming call
 * mid-meeting — telephony always wins — leaves the recorder running, the
 * timer counting, the screen saying "Recording", and the file filling with
 * nothing. The person finds out at the transcript, after the meeting.
 *
 * There is no callback for this. `mixWithOthers`, which was the mode until
 * now, explicitly does not deliver audio-focus loss; `doNotMix` does better
 * but still cannot promise it. What can be observed is the signal itself, so
 * that is what this watches.
 *
 * ## Why the threshold is so low
 *
 * Metering is dBFS. A quiet room is not quiet: a phone on a table in an empty
 * office reads somewhere around -60 to -70 dB of room tone, breathing and
 * mains hum. Digital silence — a muted input, which is what losing the
 * microphone produces — reads at the platform floor, far below that.
 *
 * So the floor is set well under any real room. Getting this wrong in the
 * generous direction costs a false warning on a genuinely silent recording;
 * getting it wrong in the strict direction costs nothing but a missed
 * warning. Neither stops the recording, which is the point: this reports, it
 * never intervenes.
 */

/** dBFS below which the input is taken to be muted rather than quiet. */
export const SILENCE_FLOOR_DB = -120;

/**
 * How long silence must last before it is worth mentioning.
 *
 * Long enough that a pause between speakers, a held breath or a lift of the
 * phone never trips it.
 */
export const SILENCE_GRACE_MS = 15_000;

export interface SilenceWatch {
  /** When the current run of silence began, or `null` if there is sound. */
  since: number | null;
  /** Whether silence has now lasted long enough to be worth saying. */
  lost: boolean;
}

export const NO_SILENCE: SilenceWatch = { since: null, lost: false };

/**
 * Fold one metering sample into the watch.
 *
 * @param watch The previous state.
 * @param metering dBFS from the recorder, or `undefined` when the platform
 *   declines to report it — which is not evidence of silence and is treated
 *   as sound, because warning on a device that simply does not meter would
 *   warn on every recording it ever made.
 * @param now Wall clock, so a run of silence spanning a sleeping phone is
 *   measured rather than counted in samples that never arrived.
 */
export function observeLevel(
  watch: SilenceWatch,
  metering: number | undefined,
  now: number,
): SilenceWatch {
  if (metering === undefined || metering > SILENCE_FLOOR_DB) return NO_SILENCE;

  const since = watch.since ?? now;
  return { since, lost: now - since >= SILENCE_GRACE_MS };
}

/**
 * What to tell somebody whose recording went quiet.
 *
 * Names the likeliest cause rather than the symptom. "No audio detected" is
 * true and useless; a person who took a call halfway through knows exactly
 * what to do with the sentence below, and a person in a genuinely silent room
 * can ignore it.
 */
export const LOST_MICROPHONE =
  'No sound is reaching the recording. Another app or a phone call may have ' +
  'taken the microphone — Android only lets one app record at a time.';
