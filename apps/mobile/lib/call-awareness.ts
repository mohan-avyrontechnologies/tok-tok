/**
 * Call awareness: what the phone will tell us about its calls, and the
 * sentences that honestly describe each answer.
 *
 * The underlying facts come from three runtime permissions, and the design
 * rule — set in the plan and enforced here — is a ladder, not a gate. Each
 * denial removes information from a recording; none of them removes the
 * feature:
 *
 *     phone state + call log + contacts   "Call with Hari · 18 min"
 *     phone state + call log              "Call with +91 98… " — attach later
 *     phone state                         "Call · 18 min" — say who afterwards
 *     nothing                             no call awareness; share-sheet
 *                                         import works exactly as before
 *
 * Kept apart from React and from the native module for the same reason
 * `lib/call-capture.ts` is: the mapping from facts to sentences is the part
 * that has to be right and the part worth testing, and neither a Kotlin file
 * nor a screen is a good place to check what a sentence claims.
 */
import { PermissionsAndroid, Platform } from 'react-native';

import {
  getCallAwareness,
  probeMicDuringCall,
  type CallAwareness,
  type MicProbeResult,
} from 'call-capture';

export { getCallAwareness, probeMicDuringCall };
export type { CallAwareness, MicProbeResult };

/**
 * Ask for the three permissions, explanation-first order assumed done by the
 * caller (the consent screen renders *before* this runs — W4 owns that).
 *
 * `requestMultiple` shows the prompts in sequence and resolves with per-
 * permission answers; a user can grant one and deny the next, which is the
 * ladder working, not an error. Returns the fresh awareness so callers never
 * act on a stale reading.
 */
export async function requestCallAwareness(): Promise<CallAwareness> {
  if (Platform.OS !== 'android') return getCallAwareness();
  await PermissionsAndroid.requestMultiple([
    PermissionsAndroid.PERMISSIONS.READ_PHONE_STATE,
    PermissionsAndroid.PERMISSIONS.READ_CALL_LOG,
    PermissionsAndroid.PERMISSIONS.READ_CONTACTS,
  ]);
  return getCallAwareness();
}

/**
 * The one-line description of the current rung, for Settings.
 *
 * Each sentence states what works *and* what the missing grant would add, so
 * the setting reads as a choice with consequences rather than a nag. The
 * fully-denied rung names the thing that still works, because "nothing will
 * happen" is false — the share-sheet route is unaffected.
 */
export function awarenessSentence(a: CallAwareness): string {
  if (!a.phoneState) {
    return (
      'Tok-Tok doesn’t watch calls. You can still share a recording from ' +
      'your phone’s recorder or any app, exactly as before.'
    );
  }
  if (!a.callLog) {
    return (
      'Tok-Tok knows when calls start and end, but not the number — you’ll ' +
      'pick the contact after each recording. Allow call-log access to file ' +
      'recordings automatically.'
    );
  }
  if (!a.contacts) {
    return (
      'Recordings are filed by number. Allow contacts access to see names ' +
      'instead.'
    );
  }
  return 'Recordings are filed under the contact you were talking to.';
}

/**
 * What the recording's title can honestly say about who it was with.
 *
 * Empty strings are how the native side spells "could not be learned", so
 * they are treated as absent, not rendered.
 */
export function callTitle(name: string, number: string): string {
  const who = name.trim() || number.trim();
  return who ? `Call with ${who}` : 'Call';
}

/** The probe's error codes, as sentences somebody mid-call can act on. */
export const PROBE_ERRORS: Record<string, string> = {
  no_active_call:
    'Start a call first, put it on speaker, then run the test during the call.',
  record_audio_not_granted:
    'Tok-Tok needs microphone permission for this test — it’s the same one voice notes use.',
  audio_record_refused:
    'This phone refused to open the microphone during a call. That is the answer: apps cannot record calls here.',
  recording_refused:
    'This phone refused to start recording during a call. That is the answer: apps cannot record calls here.',
};

/**
 * The verdict, as the sentence the decision will be made on.
 *
 * `quiet` deliberately refuses to conclude: a probe run in silence looks
 * identical to a half-muted microphone, and the fix is to talk during the
 * next run, not to ship or kill a feature on an ambiguous number.
 */
export function probeSentence(result: MicProbeResult): string {
  const detail = `peak ${result.peak} of 32767, speakerphone ${result.speakerphoneOn ? 'on' : 'off'}`;
  switch (result.verdict) {
    case 'alive':
      return `The microphone works during calls on this phone (${detail}). In-app call recording is possible here.`;
    case 'silenced':
      return `This phone silences the microphone during calls (${detail}). In-app recording would capture nothing — the phone’s own recorder is the only route here.`;
    case 'quiet':
      return `Almost nothing was heard (${detail}). Run it again and speak normally with speakerphone on before concluding anything.`;
  }
}
