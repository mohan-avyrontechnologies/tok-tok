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
