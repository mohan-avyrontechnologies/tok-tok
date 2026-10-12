/**
 * Asking the platform for the microphone.
 *
 * Separated from `microphone.ts` because `expo-audio` cannot be imported in
 * the test environment, and the part worth testing is the decision rather
 * than the call. This file is the call; that one is the decision.
 */
import { AudioModule } from 'expo-audio';

import { microphoneOutcome, type MicrophoneOutcome } from './microphone';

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
    const after = await AudioModule.requestRecordingPermissionsAsync();
    return microphoneOutcome(before, after);
  } catch {
    // The module itself failed. Not a denial, and not something Settings
    // can fix.
    return { ok: false, reason: 'unavailable' };
  }
}
