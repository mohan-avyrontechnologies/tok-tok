/**
 * How fast announcements are read, and how long an alarm rings.
 *
 * Two settings that have nothing to do with each other except where they
 * live: both are properties of *this phone* rather than of the account, and
 * both are about sound. A person with a phone in a noisy workshop and a
 * tablet on a desk wants different answers, and syncing either would quietly
 * impose one on the other — the same argument `app-lock.ts` makes about the
 * lock, and the reason neither of these reaches the server.
 *
 * Pure, with the storage half in `playback-store.ts`, so the decisions are
 * testable without a device. Same split as `app-lock.ts` / `app-lock-prompt.ts`.
 */

/** How fast to read an announcement. */
export type SpeechSpeed = 'slow' | 'normal' | 'fast';

/**
 * What each speed means to `expo-speech`, where 1.0 is the engine's own rate.
 *
 * `slow` is the default and is 0.7 — a real step down rather than the shade
 * under default this started as. The line is heard by somebody who is not
 * looking at their phone, often across a room, and the previous 0.82 was
 * still reported as too fast to catch. 0.7 is about as slow as it goes before
 * the cadence starts to sound wrong rather than deliberate.
 *
 * `normal` is 0.85 and not 1.0: the "normal" somebody reaches for when slow
 * feels laboured is still slower than conversational, because this is an
 * announcement and not a sentence in a conversation. 1.0 is `fast`, which is
 * the engine reading at its own pace and is there for anybody who finds the
 * default patronising.
 */
export const SPEECH_RATES: Record<SpeechSpeed, number> = {
  slow: 0.7,
  normal: 0.85,
  fast: 1.0,
};

export const SPEECH_SPEEDS: readonly SpeechSpeed[] = ['slow', 'normal', 'fast'];

/** What to call each one on the settings screen. */
export const SPEECH_SPEED_LABELS: Record<SpeechSpeed, string> = {
  slow: 'Slow',
  normal: 'Normal',
  fast: 'Fast',
};

/**
 * How long a reminder alarm rings before it gives up, in minutes.
 *
 * A cap exists at all because an alarm looping for ever is a phone nobody can
 * rescue from a locked drawer. Which cap is a judgement about the person's own
 * mornings, so it is theirs to make.
 *
 * Five is the default and the old fixed value, so an upgrade changes nothing
 * for anybody who does not go looking.
 */
export type RingMinutes = 1 | 2 | 5;

export const RING_MINUTES: readonly RingMinutes[] = [1, 2, 5];

export const DEFAULT_SPEECH_SPEED: SpeechSpeed = 'slow';
export const DEFAULT_RING_MINUTES: RingMinutes = 5;

/**
 * Whether this phone reads the whole announcement aloud itself.
 *
 * Default **off**, and that default is the decision rather than caution.
 *
 * Speaking aloud with the app closed means the server sends the notification
 * on a *silent* channel, because the sound is no longer the system's job —
 * the native service owns it so the line is not said twice over itself. The
 * trade is the part that bit: when the service does not run, nothing makes a
 * sound at all. The clip is gone, and there is no fallback, because the
 * silence was on purpose.
 *
 * And "does not run" is common on exactly the phones this ships to. The
 * service is woken by a data-only push, and Samsung's battery management
 * puts apps to "deep sleep" and drops those while still drawing the tray
 * notification from the other push — which no app code is needed for. The
 * result is a banner with no sound, every time, open or closed, with nothing
 * anywhere saying why.
 *
 * So the default is the path that cannot fail that way: the bundled clip,
 * played by the system, which is audible whenever the phone is. Turning this
 * on buys the name and the full sentence, and costs the guarantee.
 */
export const DEFAULT_SPEAK_ALOUD = false;

export interface PlaybackSettings {
  speechSpeed: SpeechSpeed;
  ringMinutes: RingMinutes;
  speakAloud: boolean;
}

export const DEFAULT_PLAYBACK: PlaybackSettings = {
  speechSpeed: DEFAULT_SPEECH_SPEED,
  ringMinutes: DEFAULT_RING_MINUTES,
  speakAloud: DEFAULT_SPEAK_ALOUD,
};

/** The rate to hand `expo-speech`, for a setting that may be anything. */
export function speechRate(speed: SpeechSpeed | null | undefined): number {
  return SPEECH_RATES[speed ?? DEFAULT_SPEECH_SPEED] ?? SPEECH_RATES[DEFAULT_SPEECH_SPEED];
}

/** The cap to hand the native ringer, in milliseconds. */
export function ringDurationMs(minutes: RingMinutes | null | undefined): number {
  const chosen = minutes ?? DEFAULT_RING_MINUTES;
  const valid = (RING_MINUTES as readonly number[]).includes(chosen)
    ? chosen
    : DEFAULT_RING_MINUTES;
  return valid * 60_000;
}

/**
 * Make sense of whatever was on disk.
 *
 * Anything unrecognised becomes the default rather than being rejected: this
 * is read on the path to making a sound, and a stored value from a future
 * build — or a half-written one — should cost the preference and not the
 * announcement.
 */
export function parsePlayback(raw: string | null | undefined): PlaybackSettings {
  if (!raw) return DEFAULT_PLAYBACK;

  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return DEFAULT_PLAYBACK;
  }
  if (typeof parsed !== 'object' || parsed === null) return DEFAULT_PLAYBACK;

  const record = parsed as Record<string, unknown>;
  const speed = record.speechSpeed;
  const minutes = record.ringMinutes;
  const aloud = record.speakAloud;

  return {
    speechSpeed: SPEECH_SPEEDS.includes(speed as SpeechSpeed)
      ? (speed as SpeechSpeed)
      : DEFAULT_SPEECH_SPEED,
    ringMinutes: (RING_MINUTES as readonly unknown[]).includes(minutes)
      ? (minutes as RingMinutes)
      : DEFAULT_RING_MINUTES,
    // Only a stored `true` turns it on. Anything else — absent, because this
    // build is newer than the saved settings; or junk — is the clip, which
    // is the answer that makes a sound.
    speakAloud: aloud === true,
  };
}
