/**
 * The order location is asked for, which is what Play actually reviews.
 *
 * Background location is the most heavily policed permission on the store,
 * and the rules are about sequence rather than about the request. An app that
 * prompts before explaining, or asks for "all the time" without holding
 * "while in use", is rejected after a human watches a recording of the flow —
 * not at build time, and not with a warning.
 *
 * So the property worth testing is not "does it ask" but "can it reach a
 * prompt without having explained first". `mayPrompt` is the only door to the
 * platform, and these are the tests that keep it shut.
 */
import {
  IDLE_CONSENT,
  can,
  capabilities,
  isSettled,
  mayPrompt,
  needsBackground,
  reduceConsent,
  type ConsentState,
  type LocationCapability,
  type LocationGrant,
} from '../location/permissions';

const EVERY_GRANT: LocationGrant[] = ['undetermined', 'denied', 'whenInUse', 'always'];
const EVERY_CAPABILITY: LocationCapability[] = [
  'pin',
  'liveForeground',
  'liveBackground',
  'geofence',
  'history',
];

describe('what the app may do with what it has', () => {
  it('can do nothing with no permission', () => {
    for (const grant of ['undetermined', 'denied'] as const) {
      expect(capabilities(grant, true).size).toBe(0);
    }
  });

  it('can do nothing when location itself is switched off', () => {
    // A separate question from permission, and the one people actually
    // hit — battery saver, aeroplane mode, the system toggle. Telling
    // somebody to grant a permission they already granted is the most
    // confusing possible reply.
    for (const grant of EVERY_GRANT) {
      expect(capabilities(grant, false).size).toBe(0);
    }
  });

  it('offers pins and a foreground share on "while in use"', () => {
    // Worth offering rather than refusing: a fifteen-minute share while
    // somebody watches the map is a real use, and it is most of them.
    const able = capabilities('whenInUse', true);
    expect(able.has('pin')).toBe(true);
    expect(able.has('liveForeground')).toBe(true);
  });

  it('refuses the three that genuinely need a pocket', () => {
    // A fence that only runs while somebody is looking at the app is not a
    // fence.
    const able = capabilities('whenInUse', true);
    expect(able.has('liveBackground')).toBe(false);
    expect(able.has('geofence')).toBe(false);
    expect(able.has('history')).toBe(false);
  });

  it('offers everything on "always"', () => {
    const able = capabilities('always', true);
    for (const capability of EVERY_CAPABILITY) {
      expect(able.has(capability)).toBe(true);
    }
  });

  it('agrees with itself about which need background', () => {
    // The two functions are read by different callers and must not drift:
    // anything `needsBackground` says yes to must be absent on `whenInUse`.
    for (const capability of EVERY_CAPABILITY) {
      expect(can(capability, 'whenInUse', true)).toBe(!needsBackground(capability));
    }
  });
});

describe('never prompting before explaining', () => {
  it('cannot reach a prompt from idle', () => {
    expect(mayPrompt(IDLE_CONSENT)).toBeNull();
  });

  it('cannot reach a prompt from the disclosure itself', () => {
    // The disclosure is our screen. The system prompt only becomes lawful
    // once somebody has accepted it.
    const state = reduceConsent(IDLE_CONSENT, {
      type: 'begin',
      capability: 'pin',
      grant: 'undetermined',
    });
    expect(state.step).toBe('discloseForeground');
    expect(mayPrompt(state)).toBeNull();
  });

  it('opens the door only after an affirmative choice', () => {
    let state = reduceConsent(IDLE_CONSENT, {
      type: 'begin',
      capability: 'pin',
      grant: 'undetermined',
    });
    state = reduceConsent(state, { type: 'accept' });
    expect(mayPrompt(state)).toBe('foreground');
  });

  it('closes it again on a refusal', () => {
    let state = reduceConsent(IDLE_CONSENT, {
      type: 'begin',
      capability: 'pin',
      grant: 'undetermined',
    });
    state = reduceConsent(state, { type: 'decline' });
    expect(state.step).toBe('foregroundRefused');
    expect(mayPrompt(state)).toBeNull();
  });

  it('ignores a stray accept', () => {
    // A double tap, or a screen dismissed twice. Must not advance into a
    // prompt nobody asked for.
    const stray = reduceConsent(IDLE_CONSENT, { type: 'accept' });
    expect(stray.step).toBe('idle');
    expect(mayPrompt(stray)).toBeNull();
  });
});

describe('foreground before background, always', () => {
  it('starts at the foreground disclosure even when the goal is a fence', () => {
    // Asking for "all the time" without holding "while in use" is the
    // single most common way this gets rejected.
    const state = reduceConsent(IDLE_CONSENT, {
      type: 'begin',
      capability: 'geofence',
      grant: 'undetermined',
    });
    expect(state.step).toBe('discloseForeground');
  });

  it('moves to the second disclosure once foreground is granted', () => {
    let state = reduceConsent(IDLE_CONSENT, {
      type: 'begin',
      capability: 'geofence',
      grant: 'undetermined',
    });
    state = reduceConsent(state, { type: 'accept' });
    state = reduceConsent(state, { type: 'result', grant: 'whenInUse' });
    expect(state.step).toBe('discloseBackground');
    // And still not a prompt. The second disclosure is a screen too.
    expect(mayPrompt(state)).toBeNull();
  });

  it('reaches the background prompt only after that second acceptance', () => {
    let state = reduceConsent(IDLE_CONSENT, {
      type: 'begin',
      capability: 'history',
      grant: 'whenInUse',
    });
    expect(state.step).toBe('discloseBackground');
    state = reduceConsent(state, { type: 'accept' });
    expect(mayPrompt(state)).toBe('background');
  });

  it('never asks for background for something that does not need it', () => {
    // A pin on a phone that has granted "while in use" is finished. Asking
    // for more is the kind of over-request a review flags on its own.
    for (const capability of ['pin', 'liveForeground'] as const) {
      const state = reduceConsent(IDLE_CONSENT, {
        type: 'begin',
        capability,
        grant: 'whenInUse',
      });
      expect(state.step).toBe('ready');
    }
  });
});

describe('not asking for what is already held', () => {
  it('is immediately ready when everything is granted', () => {
    for (const capability of EVERY_CAPABILITY) {
      const state = reduceConsent(IDLE_CONSENT, {
        type: 'begin',
        capability,
        grant: 'always',
      });
      expect(state.step).toBe('ready');
      expect(mayPrompt(state)).toBeNull();
    }
  });
});

describe('refusals', () => {
  it('treats a refused background as usable rather than broken', () => {
    // Foreground is still held: pins and foreground live shares work. This
    // is a real state, not an error, and a screen that treated it as
    // failure would be telling somebody a feature is unavailable while it
    // is running.
    let state = reduceConsent(IDLE_CONSENT, {
      type: 'begin',
      capability: 'history',
      grant: 'whenInUse',
    });
    state = reduceConsent(state, { type: 'accept' });
    state = reduceConsent(state, { type: 'result', grant: 'whenInUse' });
    expect(state.step).toBe('backgroundRefused');
    expect(state.grant).toBe('whenInUse');
    expect(can('pin', state.grant, true)).toBe(true);
  });

  it('distinguishes which prompt was refused', () => {
    let foreground = reduceConsent(IDLE_CONSENT, {
      type: 'begin',
      capability: 'geofence',
      grant: 'undetermined',
    });
    foreground = reduceConsent(foreground, { type: 'accept' });
    foreground = reduceConsent(foreground, { type: 'result', grant: 'denied' });
    expect(foreground.step).toBe('foregroundRefused');

    let background = reduceConsent(IDLE_CONSENT, {
      type: 'begin',
      capability: 'geofence',
      grant: 'whenInUse',
    });
    background = reduceConsent(background, { type: 'accept' });
    background = reduceConsent(background, { type: 'result', grant: 'denied' });
    expect(background.step).toBe('backgroundRefused');
  });

  it('can be asked again tomorrow', () => {
    // A refusal is terminal for this attempt and not for ever. `begin`
    // always starts from the grant as it is now, so the same button
    // produces the disclosure again rather than silently doing nothing.
    let state: ConsentState = {
      step: 'foregroundRefused',
      wanted: 'pin',
      grant: 'denied',
    };
    state = reduceConsent(state, { type: 'begin', capability: 'pin', grant: 'denied' });
    expect(state.step).toBe('discloseForeground');
  });

  it('settles only on an outcome somebody can act on', () => {
    expect(isSettled(IDLE_CONSENT)).toBe(false);
    expect(isSettled({ step: 'discloseBackground', wanted: 'history', grant: 'whenInUse' })).toBe(
      false,
    );
    expect(isSettled({ step: 'ready', wanted: 'pin', grant: 'always' })).toBe(true);
    expect(isSettled({ step: 'backgroundRefused', wanted: 'history', grant: 'whenInUse' })).toBe(
      true,
    );
  });
});

describe('the Android 11 settings trip', () => {
  it('stays in the background request across being backgrounded', () => {
    /**
     * On Android 11 and later "Allow all the time" cannot be granted from a
     * dialog — the system opens a settings page, so the app is backgrounded
     * in the middle of the flow and may be killed.
     *
     * The state has to survive that and still be in `requestBackground`
     * when the app returns, so the result can be read then. Nothing here
     * depends on a callback that a killed process would never receive.
     */
    let state = reduceConsent(IDLE_CONSENT, {
      type: 'begin',
      capability: 'history',
      grant: 'whenInUse',
    });
    state = reduceConsent(state, { type: 'accept' });
    expect(state.step).toBe('requestBackground');

    // Returning from settings, having granted it.
    state = reduceConsent(state, { type: 'result', grant: 'always' });
    expect(state.step).toBe('ready');
  });

  it('handles coming back from settings having granted nothing', () => {
    let state = reduceConsent(IDLE_CONSENT, {
      type: 'begin',
      capability: 'history',
      grant: 'whenInUse',
    });
    state = reduceConsent(state, { type: 'accept' });
    state = reduceConsent(state, { type: 'result', grant: 'whenInUse' });
    expect(state.step).toBe('backgroundRefused');
  });
});
