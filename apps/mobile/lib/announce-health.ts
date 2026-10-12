/**
 * Why an announcement that is switched on will still not be heard.
 *
 * The feature has an unusually long chain between "on" and "audible", and
 * every link in it fails silently. The switch says yes, the server
 * classifies the message, the push arrives, the notification appears — and
 * nothing is spoken, with nothing anywhere saying why. Somebody in that
 * position reasonably concludes the feature is broken.
 *
 * It took a device log to establish what was actually happening on one
 * phone:
 *
 *     STREAM_NOTIFICATION   Muted: true   streamVolume: 0 / 15
 *     STREAM_ALARM          Muted: false  streamVolume: 11 / 15
 *
 * An announcement is a notification sound, so it plays on the notification
 * stream, and that stream was turned off. Everything else was correct: the
 * channel existed at HIGH importance, the clip was bundled and resolving.
 * The app had nothing to apologise for and no way to say so.
 *
 * ## What this can and cannot see
 *
 * Deliberately honest about the difference, because the gap is the whole
 * reason the warning is worded the way it is.
 *
 * **Can see**: whether notifications are permitted at all, whether the
 * channel exists, and whether the person has silenced that channel in
 * system settings — all readable through `expo-notifications`.
 *
 * **Cannot see**: the notification stream's volume. Android exposes it
 * through `AudioManager.getStreamVolume`, which needs a native module;
 * there is no JavaScript API for it in Expo. Adding one is a native change,
 * which means a new build rather than an over-the-air update.
 *
 * So the volume line is advice rather than a detected fault, and it says so
 * — "you will only hear these if…" rather than "your volume is off". An app
 * that claims to know something it cannot check is worse than one that
 * explains the thing to check.
 */

/** What the system reports about the channel an announcement arrives on. */
export interface ChannelState {
  /** Null when the channel does not exist on this device. */
  importance: number | null;
  /** 'default' | 'custom' | null — null is a channel with no sound at all. */
  sound: string | null;
}

export type AnnounceProblem =
  /** Notifications are refused outright. Nothing arrives, spoken or not. */
  | 'notifications-off'
  /** No channel, so a push naming it lands somewhere with no clip. */
  | 'channel-missing'
  /** The person turned this channel down in system settings. */
  | 'channel-silenced';

/** `AndroidImportance.HIGH` in expo's enum — the value these are created with. */
export const HIGH_IMPORTANCE = 6;

/**
 * Everything standing between "announcements are on" and hearing one.
 *
 * Returns an empty list when nothing detectable is wrong — which is not the
 * same as "it will definitely be audible", because the stream volume is
 * outside what any of this can read.
 *
 * @param enabled Whether the person has announcements switched on at all.
 *   Nothing is reported when they have not: a warning about a feature
 *   somebody has deliberately turned off is nagging.
 */
export function announceProblems(
  enabled: boolean,
  permitted: boolean,
  channel: ChannelState | null,
): AnnounceProblem[] {
  if (!enabled) return [];

  // Checked first and alone. With notifications refused there is no channel
  // to inspect and nothing else worth saying — listing three faults when one
  // of them causes the other two reads as noise.
  if (!permitted) return ['notifications-off'];

  if (!channel || channel.importance === null) return ['channel-missing'];

  const problems: AnnounceProblem[] = [];
  // Below HIGH means a heads-up and a sound became a quiet line in the
  // shade. Android only ever lowers a channel on the person's instruction,
  // so this is their decision being reported back, not a fault.
  if (channel.importance < HIGH_IMPORTANCE) problems.push('channel-silenced');
  // A channel kept at HIGH with its sound removed: same outcome, different
  // switch, and worth naming separately because the fix is a different
  // screen.
  else if (channel.sound === null) problems.push('channel-silenced');

  return problems;
}

/** What to tell somebody, for each thing that is actually wrong. */
export function announceProblemMessage(problem: AnnounceProblem): string {
  switch (problem) {
    case 'notifications-off':
      return 'Notifications are turned off for Tok-Tok, so nothing can be announced. Turn them on in Settings.';
    case 'channel-missing':
      return 'This version cannot play announcements. Install the latest version to hear them.';
    case 'channel-silenced':
      return 'Announcements are silenced in your phone’s notification settings. Turn the sound back on for "Spoken announcements".';
  }
}

/**
 * The standing caveat, shown whenever announcements are on.
 *
 * Not a detected fault — see the note at the top of this file. It is here
 * because the notification volume is the single most likely reason somebody
 * hears nothing, it is invisible from inside the app, and it is separate
 * from the volume most people think of as "the volume": media and alarms
 * each have their own, and a phone can be loud for both while silent for
 * this.
 */
export const VOLUME_CAVEAT =
  'You will only hear these if your phone’s notification volume is turned up. Media and alarm volumes are separate from it.';
