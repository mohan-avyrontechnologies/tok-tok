/**
 * Reading an announcement out loud when nothing is running.
 *
 * The bundled clips can never say a name — they are recorded before any
 * message exists — so a closed phone said "You got a meeting message" while
 * an open one said "Hey Uday, you got a meeting message". The line with the
 * name in it has always been in the push. This module is the native half that
 * can read it.
 *
 * ## What JavaScript actually does here
 *
 * Very little, and that is the design. The speaking happens in a process
 * woken by Firebase with no React context and no session, so nothing in this
 * file is running at the moment it matters. What is left is:
 *
 * - telling the native side what the person chose, because it cannot read
 *   `expo-secure-store` or ask the server;
 * - answering whether this phone has an engine, so the settings screen can
 *   say what will happen and the server can be told whether to send a silent
 *   channel.
 *
 * Everything else — Do Not Disturb, the ringer, the volume, the channel
 * switch, the fallback to the clip — is decided natively, in
 * `AnnounceSpeakerService`, because that is where the decision has to be made.
 */
import { NativeModule, requireNativeModule } from 'expo';
import { Platform } from 'react-native';

import type { SpeakerAvailability, SpeakerSoundState } from './src/AnnounceSpeaker.types';

export * from './src/AnnounceSpeaker.types';

declare class AnnounceSpeakerNativeModule extends NativeModule {
  getAvailability(): SpeakerAvailability;
  getSoundState(): SpeakerSoundState;
  /** Mirror the person's choices in, for a process that cannot ask. */
  configure(enabled: boolean, rate: number): Promise<void>;
  /** Read a line now, for the settings screen's preview. */
  preview(line: string, language: string): Promise<void>;
}

const native: AnnounceSpeakerNativeModule | null = (() => {
  if (Platform.OS !== 'android') return null;
  try {
    return requireNativeModule<AnnounceSpeakerNativeModule>('AnnounceSpeaker');
  } catch {
    return null;
  }
})();

const UNSUPPORTED: SpeakerAvailability = {
  available: false,
  reason: 'unsupported_platform',
  languages: [],
};

/**
 * Whether this phone could read an announcement aloud.
 *
 * Cheap and side-effect free — it asks the engine what it has and speaks
 * nothing. Safe on every render of a settings screen.
 */
export function getAvailability(): SpeakerAvailability {
  return native?.getAvailability() ?? UNSUPPORTED;
}

export function isAvailable(): boolean {
  return getAvailability().available;
}

/**
 * The system conditions standing between an announcement and being heard.
 *
 * Null where this cannot be asked — another platform, or a build without the
 * module — and a caller must treat that as "unknown" rather than "fine". The
 * whole reason this exists is that the app used to have no way to tell the
 * difference between a phone that refused to make a sound and a feature that
 * was broken, and inventing an answer here would put that back.
 */
export function getSoundState(): SpeakerSoundState | null {
  if (native === null) return null;
  try {
    return native.getSoundState();
  } catch {
    // An older build of the module, which has the module but not this
    // function. Unknown, same as absent.
    return null;
  }
}

/**
 * Hand the native side the settings it cannot look up.
 *
 * Call on launch and whenever the speaking speed changes. `enabled` is a
 * local kill switch that defaults to off natively, so this call is also what
 * confirms a build should speak at all — an upgrade stays quiet until the app
 * has run once.
 */
export async function configure(enabled: boolean, rate: number): Promise<void> {
  await native?.configure(enabled, rate);
}

/** Read a line now, so somebody can hear what the setting does. */
export async function preview(line: string, language: string): Promise<void> {
  await native?.preview(line, language);
}
