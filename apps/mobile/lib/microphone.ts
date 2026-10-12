/**
 * Asking for the microphone, and saying the right thing when the answer is
 * no.
 *
 * Three screens record audio — a voice message, a voice note, and "say it
 * instead" on a reminder — and each had its own copy of this, which is how
 * all three told somebody the same wrong thing at the same time.
 *
 * ## The failure that produced this file
 *
 * `RECORD_AUDIO` went missing from the manifest: the camera work set
 * `microphonePermission: false` on the image-picker plugin, which does not
 * mean "the picker has no use for it" but `withBlockedPermissions` — a
 * `tools:node="remove"` that strips the permission app-wide, beating both
 * the `android.permissions` list and expo-audio's own plugin.
 *
 * Android cannot prompt for a permission an app has not declared. So the
 * request returned `granted: false, canAskAgain: false` immediately, and
 * the code read that as "permanently denied" — which is what it means
 * *every other time* — and told people to turn the microphone on in
 * Settings. There was no microphone entry in Settings to turn on, because
 * the app had never asked for one. Three screens, confidently sending
 * somebody to a page that could not help them.
 *
 * Pure on purpose — no native import. `expo-audio` cannot be loaded in
 * the test environment, and the decision below is exactly the part that
 * needs testing, so asking the platform lives next door in
 * `microphone-prompt.ts`.
 *
 * ## Telling the two apart
 *
 * There is no flag for "this permission is not in your manifest". What
 * distinguishes it is the *sequence*: a permission nobody has answered yet
 * reads `undetermined`, and asking for it should produce a prompt. If the
 * answer comes back "no, and do not ask again" without a prompt ever
 * appearing, nobody denied anything — the request could not be made. That
 * is a broken build, and saying so is more useful than blaming a setting
 * the person cannot find.
 */
/** What a permission looked like before and after asking. */
export interface PermissionShape {
  granted: boolean;
  canAskAgain: boolean;
  status: string;
}

export type MicrophoneOutcome =
  | { ok: true }
  /** They said not now. The prompt will come back. */
  | { ok: false; reason: 'denied' }
  /** They said never again. Only Settings can undo it. */
  | { ok: false; reason: 'blocked' }
  /** The prompt never appeared, because the build cannot ask. */
  | { ok: false; reason: 'unavailable' };

/**
 * Read the two answers and decide which of the three refusals this is.
 *
 * Pure, so the sequence that distinguishes a missing permission from a
 * denied one can be asserted rather than reasoned about — it is subtle,
 * it is invisible on a developer's phone where the permission has always
 * been granted, and getting it wrong misdirects somebody three different
 * ways in three different screens.
 */
export function microphoneOutcome(
  before: PermissionShape,
  after: PermissionShape,
): MicrophoneOutcome {
  if (after.granted) return { ok: true };
  if (after.canAskAgain) return { ok: false, reason: 'denied' };

  // No prompt can have been shown: nobody had answered before the request,
  // and the request came back refusing to ask again. An actual "never
  // again" requires somebody to have been asked at least once.
  if (before.status === 'undetermined' && !before.granted) {
    return { ok: false, reason: 'unavailable' };
  }
  return { ok: false, reason: 'blocked' };
}

/**
 * What to tell somebody, for the thing they were trying to do.
 *
 * @param purpose Completes "Tok-Tok needs the microphone to …".
 */
export function microphoneMessage(reason: 'denied' | 'blocked' | 'unavailable', purpose: string): string {
  switch (reason) {
    case 'denied':
      return `Tok-Tok needs the microphone to ${purpose}.`;
    case 'blocked':
      return `Microphone access is off for Tok-Tok. Turn it on in Settings to ${purpose}.`;
    case 'unavailable':
      // Deliberately does not mention Settings. There is no entry there to
      // change, and sending somebody to look for one is the whole mistake
      // this replaces.
      return 'This version of Tok-Tok cannot use the microphone. Install the latest version to record again.';
  }
}
