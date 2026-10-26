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

import { Platform } from 'react-native';
import { requestNotificationPermissionsAsync, setAudioModeAsync } from 'expo-audio';

import { aroundSystemUi } from './system-ui';

/**
 * Put the session into recording mode.
 *
 * `playsInSilentMode` is for iOS, where a device on the silent switch
 * otherwise records nothing audible back.
 *
 * @param inBackground Whether the recording should survive the app being
 *   hidden. A meeting wants this — somebody puts the phone down for twenty
 *   minutes and the microphone has to stay open. A voice message does not: it
 *   lasts seconds, ends with the sender watching, and on Android the only way
 *   to grant it would be to post an ongoing notification about a recording
 *   that is already over.
 */
export async function holdMicrophone({ inBackground = false } = {}): Promise<void> {
  await setAudioModeAsync({
    allowsRecording: true,
    playsInSilentMode: true,
    allowsBackgroundRecording: inBackground,
    // `doNotMix` rather than the default `mixWithOthers`, which does not
    // deliver audio-focus loss at all — its own documentation says so. That
    // silence was the problem: a call arriving mid-meeting took the
    // microphone, the recorder carried on, and nothing was told.
    //
    // It asks for exclusive focus, so starting a recording now pauses other
    // audio. For a meeting recorder that is the right trade — somebody
    // recording a meeting is not also listening to something else — and it is
    // what `setActiveForLockScreen` requires anyway.
    interruptionMode: 'doNotMix',
  });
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
 *
 * `allowsBackgroundRecording` goes back to false with it. Left on, the next
 * recording of any kind inherits a foreground service it never asked for,
 * which on Android means a voice message posts a notification.
 */
export async function releaseMicrophone(): Promise<void> {
  try {
    await setAudioModeAsync({
      allowsRecording: false,
      playsInSilentMode: true,
      allowsBackgroundRecording: false,
    });
  } catch {
    // Nothing useful to do. The session is the platform's to manage and the
    // next recording sets the mode it needs regardless.
  }
}

/**
 * Whether Android will let a recording keep the microphone while hidden.
 *
 * Background recording runs in a foreground service, and a foreground service
 * must post a notification — so this is a notification permission question
 * wearing a microphone costume. `expo-audio` throws from
 * `prepareToRecordAsync` when the permission is missing, which is too late to
 * do anything but fail, so it is asked here first.
 *
 * Answers `true` off Android without asking anything. The function
 * `requestNotificationPermissionsAsync` is Android-only and throws elsewhere,
 * and iOS gates background audio on a build capability rather than a runtime
 * grant — so there is no question to put to an iPhone.
 *
 * Never throws. A permission check that fails is a permission not granted,
 * and the caller's job either way is to record without the background half.
 */
export async function canRecordWhileHidden(): Promise<boolean> {
  if (Platform.OS !== 'android') return true;
  try {
    // Wrapped, because this puts Android's notification-permission dialog in
    // front of the person and that takes the app out of `active`.
    //
    // This is the bug that made "Record a meeting" ask for the phone's
    // unlock. The app lock engages on returning from a departure it does not
    // recognise as its own, and every launch Tok-Tok makes for itself is
    // supposed to be marked — but this one never was. So the sequence was:
    // tap Record, Android asks about notifications, the app leaves `active`,
    // the dialog is answered, the app comes back, the lock sees a departure
    // it cannot account for and challenges. Every time, before the recording
    // had begun.
    //
    // It was also the quietest possible instance of it: the other paths all
    // ask through `askForMicrophone`, which has been wrapped since
    // `system-ui.ts` was written, and this one is a notification question
    // wearing a microphone costume.
    const { granted } = await aroundSystemUi(
      () => requestNotificationPermissionsAsync(),
      'background-recording-notification',
    );
    return granted;
  } catch {
    return false;
  }
}
