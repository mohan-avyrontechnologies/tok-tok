/**
 * What to say about recording the call the phone is on.
 *
 * The native module answers in codes; this turns them into the sentence a
 * person reads. Kept apart from the module and from React because the mapping
 * is the part that has to be right and the part worth testing, and neither a
 * Kotlin file nor a screen is a good place to check what a sentence claims.
 *
 * The governing rule, which every sentence here has to respect: on a normal
 * install this will never work, and saying anything that implies otherwise —
 * "try again", "check your settings", "grant permission" — sends somebody
 * looking for a switch that does not exist.
 */

import { getAvailability, type CallCaptureAvailability } from 'call-capture';

export type { CallCaptureAvailability };

export interface CallCaptureState {
  /** Whether to render the control at all. */
  offer: boolean;
  /** Whether it can be pressed now. */
  enabled: boolean;
  /** What to show beneath it. `null` when there is nothing worth saying. */
  explanation: string | null;
}

/**
 * The sentence for a device that can never do this.
 *
 * Deliberately explains the *shape* of the limitation rather than naming the
 * permission. "CAPTURE_AUDIO_OUTPUT is signature|privileged" is accurate and
 * unreadable; what somebody needs to know is that this is not a setting they
 * have missed, and that there is another way to get the same result.
 */
export const NOT_PRIVILEGED =
  'Android does not let apps record cellular calls unless they are built into ' +
  'the phone’s system software, so Tok-Tok cannot record this call directly. ' +
  'Record it with your phone’s own call recorder and share it to Tok-Tok ' +
  'instead — you get the same transcript and summary.';

const SENTENCES: Record<string, string | null> = {
  ok: null,
  not_privileged: NOT_PRIVILEGED,
  source_unavailable:
    'This phone has the right permissions but does not provide call audio to ' +
    'apps. Record with your phone’s own call recorder and share it to Tok-Tok.',
  // Not a failure, and not worth a sentence in red: it is simply the state of
  // a phone that is not on a call.
  no_active_call: 'Start or answer a call, then come back and press record.',
  busy: 'Something is already recording.',
  unsupported_platform: null,
};

/**
 * Turn a capability answer into what the screen should do.
 *
 * `offer` is false only where the control would be permanently dead — there
 * is no point showing a button that can never be pressed on this hardware.
 * The explanation still comes back, so a screen can say why the thing it is
 * not showing is absent, which is better than the feature silently not
 * existing.
 */
export function describeCallCapture(availability: CallCaptureAvailability): CallCaptureState {
  const explanation = SENTENCES[availability.reason] ?? null;

  return {
    offer: availability.everPossible,
    enabled: availability.available,
    explanation,
  };
}

/** Ask the platform, and translate in one step. */
export function callCaptureState(): CallCaptureState {
  return describeCallCapture(getAvailability());
}
