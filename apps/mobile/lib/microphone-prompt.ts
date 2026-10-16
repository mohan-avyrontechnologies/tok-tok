/**
 * Asking the platform for the microphone.
 *
 * Separated from `microphone.ts` because `expo-audio` cannot be imported in
 * the test environment, and the part worth testing is the decision rather
 * than the call. This file is the call; that one is the decision.
 */
import { AudioModule } from 'expo-audio';

import { microphoneOutcome, type MicrophoneOutcome } from './microphone';
import { aroundSystemUi } from './system-ui';

/**
 * Ask for the microphone. Returns what happened, never throws.
 *
 * Reads the current state first, which costs one cheap call and is the
 * only way to know afterwards whether a prompt was ever possible.
 */
export async function askForMicrophone(): Promise<MicrophoneOutcome> {
  try {
    const before = await AudioModule.getRecordingPermissionsAsync();
    if (before.granted) return { ok: true };
    // Wrapped so the app lock does not treat Android's own permission
    // dialog as the person leaving Tok-Tok. See `system-ui.ts`.
    const after = await aroundSystemUi(
      () => AudioModule.requestRecordingPermissionsAsync(),
      'microphone-permission',
    );
    return microphoneOutcome(before, after);
  } catch {
    // The module itself failed. Not a denial, and not something Settings
    // can fix.
    return { ok: false, reason: 'unavailable' };
  }
}
