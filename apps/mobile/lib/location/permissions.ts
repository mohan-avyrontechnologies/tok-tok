/**
 * Asking for location, in the order Google requires it to be asked.
 *
 * Pure — no native import. The platform grants permissions; this decides what
 * may be asked for, when, and what the app is allowed to do with whatever
 * came back.
 *
 * ## Why this is a state machine and not two function calls
 *
 * Background location is the most heavily policed permission on the Play
 * Store, and the rules are about *sequence* rather than about the request
 * itself. An app that prompts before explaining, or asks for background
 * access in the same breath as foreground, is rejected — not warned, and not
 * at build time, but after a human watches a screen recording of the flow.
 *
 * The sequence Play requires:
 *
 *  1. An in-app disclosure, before any system prompt, naming the feature and
 *     saying that location is collected **even when the app is closed or not
 *     in use**. In the app itself — a privacy policy link does not count.
 *  2. An affirmative choice. "Continue" and "Not now" must both be real; a
 *     dialog with one button is not consent.
 *  3. Foreground permission first, on its own.
 *  4. Only later, and only if a feature actually needs it, a *second*
 *     disclosure and then the background request. On Android 11 and later
 *     "Allow all the time" cannot be granted from a dialog at all — the
 *     system sends people to a settings page — so this step has to survive
 *     the app being backgrounded in the middle of it.
 *
 * Encoding that here, with tests, is the difference between following the
 * policy and believing we follow it.
 *
 * ## The other reason this is separate
 *
 * "What is this app allowed to do right now" has five answers, not two, and
 * every screen needs it. A phone with foreground permission can drop a pin
 * and can share live *while the app is open*; it cannot keep sharing from a
 * pocket, cannot run a geofence, and cannot record history. Collapsing that
 * into a boolean is how a feature ends up silently doing nothing.
 */

/** What the operating system has granted. */
export type LocationGrant =
  /** Never asked. */
  | 'undetermined'
  /** Asked and refused. */
  | 'denied'
  /** Granted while the app is in use. */
  | 'whenInUse'
  /** Granted all the time, including from the background. */
  | 'always';

/** Things this app does with location. */
export type LocationCapability =
  /** Attach a single coordinate to a message. */
  | 'pin'
  /** Keep a share updating while the app is on screen. */
  | 'liveForeground'
  /** Keep a share updating from a pocket. */
  | 'liveBackground'
  /** Fire a reminder on arriving or leaving. */
  | 'geofence'
  /** Record the person's own movements over time. */
  | 'history';

/**
 * What the app may actually do, given the grant and the hardware.
 *
 * `servicesEnabled` is a separate question from permission and is the one
 * people actually hit: location switched off at the system level, in a
 * battery saver profile, or on a phone in aeroplane mode. A permission that
 * was granted is not a fix the app can offer, and telling somebody to grant
 * a permission they already granted is the most confusing possible reply.
 */
export function capabilities(
  grant: LocationGrant,
  servicesEnabled: boolean,
): ReadonlySet<LocationCapability> {
  if (!servicesEnabled) return new Set();

  switch (grant) {
    case 'always':
      // Everything. Geofencing and history are the two that genuinely
      // require background access — a fence that only runs while somebody
      // is looking at the app is not a fence.
      return new Set<LocationCapability>([
        'pin',
        'liveForeground',
        'liveBackground',
        'geofence',
        'history',
      ]);
    case 'whenInUse':
      // A pin and a live share that lasts as long as the app is open. Worth
      // offering rather than refusing: a fifteen-minute share while
      // somebody watches the map is a real use, and it is most of them.
      return new Set<LocationCapability>(['pin', 'liveForeground']);
    case 'denied':
    case 'undetermined':
      return new Set();
  }
}

export function can(
  capability: LocationCapability,
  grant: LocationGrant,
  servicesEnabled: boolean,
): boolean {
  return capabilities(grant, servicesEnabled).has(capability);
}

/** Whether a capability needs the background grant at all. */
export function needsBackground(capability: LocationCapability): boolean {
  return (
    capability === 'liveBackground' ||
    capability === 'geofence' ||
    capability === 'history'
  );
}

// --- the consent flow -------------------------------------------------------

export type ConsentStep =
  /** Nothing in progress. */
  | 'idle'
  /** Our own screen, before any system prompt. Play requires this first. */
  | 'discloseForeground'
  /** The system dialog is up. */
  | 'requestForeground'
  /** They said no — to us, or to the system. */
  | 'foregroundRefused'
  /** Our own screen again, for the stricter ask. */
  | 'discloseBackground'
  /**
   * The system is handling the background request.
   *
   * On Android 11+ this means a settings page rather than a dialog, so the
   * app is backgrounded while it happens and this state has to survive that.
   */
  | 'requestBackground'
  /** Foreground granted, background refused. Some features work. */
  | 'backgroundRefused'
  /** Everything the requested feature needs. */
  | 'ready';

export interface ConsentState {
  step: ConsentStep;
  /** What this run is trying to turn on, which decides how far it goes. */
  wanted: LocationCapability | null;
  grant: LocationGrant;
}

export const IDLE_CONSENT: ConsentState = {
  step: 'idle',
  wanted: null,
  grant: 'undetermined',
};

export type ConsentEvent =
  /** Somebody tapped something that needs location. */
  | { type: 'begin'; capability: LocationCapability; grant: LocationGrant }
  /** They accepted our disclosure. The system prompt may now be shown. */
  | { type: 'accept' }
  /** They declined our disclosure, or dismissed the system prompt. */
  | { type: 'decline' }
  /** The platform answered. */
  | { type: 'result'; grant: LocationGrant };

/**
 * Advance the flow.
 *
 * Pure, and deliberately the only thing that decides whether a system prompt
 * may be shown — `requestForeground` and `requestBackground` are the *only*
 * two states in which the caller is allowed to call the platform. That is
 * what makes "never prompt before disclosing" a property of the machine
 * rather than a rule somebody has to remember at every call site.
 */
export function reduceConsent(state: ConsentState, event: ConsentEvent): ConsentState {
  switch (event.type) {
    case 'begin': {
      const wanted = event.capability;

      // Already sufficient. Asking again for something already granted is
      // a dialog that confuses more than it protects, and on Android a
      // second request for a granted permission does not even appear.
      if (!needsBackground(wanted)) {
        if (event.grant === 'whenInUse' || event.grant === 'always') {
          return { step: 'ready', wanted, grant: event.grant };
        }
      } else if (event.grant === 'always') {
        return { step: 'ready', wanted, grant: event.grant };
      }

      // Foreground first, always, even when the goal is background. Asking
      // for "all the time" without holding "while in use" is the single
      // most common way this gets rejected.
      if (event.grant === 'whenInUse' && needsBackground(wanted)) {
        return { step: 'discloseBackground', wanted, grant: event.grant };
      }

      return { step: 'discloseForeground', wanted, grant: event.grant };
    }

    case 'accept':
      if (state.step === 'discloseForeground') {
        return { ...state, step: 'requestForeground' };
      }
      if (state.step === 'discloseBackground') {
        return { ...state, step: 'requestBackground' };
      }
      // Accepting from anywhere else is a stray tap — a double press, or a
      // screen that was already dismissed. Ignored rather than advancing
      // into a prompt nobody asked for.
      return state;

    case 'decline':
      if (state.step === 'discloseForeground' || state.step === 'requestForeground') {
        return { ...state, step: 'foregroundRefused' };
      }
      if (state.step === 'discloseBackground' || state.step === 'requestBackground') {
        // Foreground is still held. This is a real, usable state — pins and
        // foreground live shares work — and not an error.
        return { ...state, step: 'backgroundRefused' };
      }
      return state;

    case 'result': {
      const grant = event.grant;
      const wanted = state.wanted;

      if (grant === 'denied' || grant === 'undetermined') {
        // Refused at the system prompt. Which refusal it was depends on
        // which prompt was up.
        return {
          ...state,
          grant,
          step: state.step === 'requestBackground' ? 'backgroundRefused' : 'foregroundRefused',
        };
      }

      if (grant === 'always') return { ...state, grant, step: 'ready' };

      // `whenInUse`, and what it means depends entirely on which prompt was
      // up. Coming back from the *background* request still holding only
      // "while in use" is a refusal — they saw the settings page and chose
      // not to. Reading it as "now show the background disclosure" would put
      // that screen in front of them again, and again, every time they
      // declined: a loop with no way out but force-quitting.
      if (state.step === 'requestBackground') {
        return { ...state, grant, step: 'backgroundRefused' };
      }

      // Coming back from the foreground request, this is the gateway to the
      // second ask for anything that needs it.
      if (wanted !== null && needsBackground(wanted)) {
        return { ...state, grant, step: 'discloseBackground' };
      }
      return { ...state, grant, step: 'ready' };
    }
  }
}

/**
 * Whether the caller may call the platform right now.
 *
 * The one function every call site should ask before prompting. Returning
 * false is not an error — it means the flow has not reached a point where a
 * prompt would be lawful.
 */
export function mayPrompt(state: ConsentState): 'foreground' | 'background' | null {
  if (state.step === 'requestForeground') return 'foreground';
  if (state.step === 'requestBackground') return 'background';
  return null;
}

/**
 * Whether the flow ended somewhere the person can act on.
 *
 * A refusal is terminal for this attempt and not for ever: somebody who
 * declines today and taps the same button tomorrow gets the disclosure
 * again, because `begin` always starts from the grant as it is now.
 */
export function isSettled(state: ConsentState): boolean {
  return (
    state.step === 'ready' ||
    state.step === 'foregroundRefused' ||
    state.step === 'backgroundRefused'
  );
}
