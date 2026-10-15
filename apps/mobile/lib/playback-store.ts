/**
 * Where the playback settings live on the phone, and who gets told.
 *
 * The storage half of `playback.ts`, split off for the same reason as
 * `app-lock-prompt.ts`: `expo-secure-store` cannot be imported under jest and
 * the decisions worth testing are next door.
 *
 * ## Why there is a cached copy
 *
 * `announce.speak` is called from a socket handler and is synchronous — it has
 * to be, because it races five messages arriving together and the latest is
 * the one worth hearing. It cannot await a disk read. So the settings are
 * loaded once at startup, kept in memory, and written through on change.
 *
 * The cache is the reason this module exists at all rather than each caller
 * reading storage. A stale rate is a sentence read at the wrong speed; a
 * stale ring duration is only consulted when an alarm is scheduled, which is
 * after a resync, which happens on every foreground.
 */
import * as speaker from 'announce-speaker';
import * as SecureStore from 'expo-secure-store';

import {
  DEFAULT_PLAYBACK,
  parsePlayback,
  speechRate,
  type PlaybackSettings,
} from './playback';

const KEY = 'playback';

let cached: PlaybackSettings = DEFAULT_PLAYBACK;
let loaded = false;

/**
 * What this phone is set to, without touching the disk.
 *
 * Returns the defaults until `loadPlayback` has run, which is deliberate:
 * everything that reads this is making a sound right now, and the default is
 * a correct answer rather than a placeholder.
 */
export function playback(): PlaybackSettings {
  return cached;
}

/** Read the stored settings into the cache. Call once, at startup. */
export async function loadPlayback(): Promise<PlaybackSettings> {
  if (loaded) return cached;
  try {
    cached = parsePlayback(await SecureStore.getItemAsync(KEY));
  } catch {
    // No store, or a keychain that refused. The defaults are usable.
    cached = DEFAULT_PLAYBACK;
  }
  loaded = true;
  mirror();
  return cached;
}

/**
 * Hand the speaking rate to the native side, which cannot read any of this.
 *
 * `AnnounceSpeakerService` runs in a process woken by Firebase: no React
 * context, no session, and no way into `expo-secure-store`. So whatever the
 * person chose has to be copied somewhere native can see it, and this is the
 * one call that does it.
 *
 * It is also the local kill switch. Native defaults `enabled` to false, so a
 * build that has never run does not start talking out loud — this call is
 * what confirms the app is here and configured.
 *
 * Failures are swallowed. Off Android the module is absent, and a phone with
 * no engine has no use for the setting anyway.
 */
function mirror(): void {
  // `enabled` is the person's choice now, not merely "JavaScript has run".
  // Off means the native service declines every announcement, which is what
  // leaves the system free to play the clip — see `DEFAULT_SPEAK_ALOUD`.
  void speaker.configure(cached.speakAloud, speechRate(cached.speechSpeed)).catch(() => {});
}

/**
 * Change a setting, and have it take effect before the write finishes.
 *
 * The cache is updated first on purpose. Somebody who moves the speed to Fast
 * and immediately triggers an announcement should hear Fast, not whatever the
 * keychain had a moment ago — and a write that fails should still leave the
 * app behaving the way the screen says it does until it is next launched.
 */
export async function savePlayback(next: Partial<PlaybackSettings>): Promise<PlaybackSettings> {
  cached = { ...cached, ...next };
  loaded = true;
  try {
    await SecureStore.setItemAsync(KEY, JSON.stringify(cached));
  } catch {
    // Nothing to tell the person: the setting is live, it just will not
    // survive a restart. Reporting a keychain failure on a speech-rate
    // control would be noise about something they cannot act on.
  }
  mirror();
  return cached;
}

/** Forget everything, for tests and for a sign-out that resets the device. */
export function resetPlaybackCache(): void {
  cached = DEFAULT_PLAYBACK;
  loaded = false;
}
