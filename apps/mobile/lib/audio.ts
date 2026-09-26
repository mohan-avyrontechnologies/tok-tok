/**
 * Taking the microphone, and giving it back.
 *
 * Recording needs the audio session put into a recording mode. Stopping the
 * recorder does not undo that, and nothing else does either — so a session
 * opened for one utterance stayed open for the life of the app.
 *
 * The symptom is not subtle and is easy to misread. Android shows its
 * recording indicator for as long as the session is held, so after tapping
 * Done the status bar still says the microphone is live. Everybody who sees
 * that concludes the button did not work — and they are right to, because
 * from outside there is no difference between "still recording" and "stopped
 * recording but still holding the microphone". The app had also, in fact,
 * kept the microphone reserved from another app for no reason.
 *
 * So the two halves live together here, and every path that takes the
 * microphone has a matching release: finishing, cancelling, and failing.
 */

import { setAudioModeAsync } from 'expo-audio';

/**
 * Put the session into recording mode.
 *
 * `playsInSilentMode` is for iOS, where a device on the silent switch
 * otherwise records nothing audible back.
 */
export async function holdMicrophone(): Promise<void> {
  await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true });
}

/**
 * Hand it back.
 *
 * Deliberately never throws. It is called from `finally` blocks and from
 * error paths, where the recording has already failed and the person has
 * already been told; a second failure raised from the cleanup would replace
 * that message with a less useful one, or lose it entirely.
 *
 * `playsInSilentMode` stays on so playing a received voice note still works
 * on a phone that is on silent — that is a separate concern from holding the
 * microphone, and turning it off here would break it.
 */
export async function releaseMicrophone(): Promise<void> {
  try {
    await setAudioModeAsync({ allowsRecording: false, playsInSilentMode: true });
  } catch {
    // Nothing useful to do. The session is the platform's to manage and the
    // next recording sets the mode it needs regardless.
  }
}
