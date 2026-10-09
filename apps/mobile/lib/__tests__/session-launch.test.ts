/**
 * What a cold start paints, before any network call.
 *
 * This is one line of logic and it has broken the app twice, both times in
 * a way no test caught and no log recorded: the navigator holds the splash
 * screen while the status is `loading`, so a launch that fails to leave that
 * state is a permanently blank screen. There is nothing to read and nothing
 * to tap. The only recovery anybody found was clearing the app's data, which
 * also signs them out.
 *
 * The second failure is the instructive one. `setStatus('authenticated')`
 * sat inside `if (snapshot)`, so the app launched correctly whenever a
 * cached profile happened to be there — which is almost always, on the
 * machine of whoever wrote it. The snapshot is written unawaited after
 * sign-in, so the case that breaks is "signed in, then killed the app
 * promptly" — a fresh install, in other words, which is exactly what a
 * tester does first and a developer almost never does.
 */

import { statusAtLaunch } from '../session';

describe('what a cold start paints', () => {
  it('shows the app when a refresh token was stored', () => {
    expect(statusAtLaunch(true)).toBe('authenticated');
  });

  it('shows sign-in when there is no token', () => {
    expect(statusAtLaunch(false)).toBe('anonymous');
  });

  it.each([true, false])('never stays loading (token present: %s)', (hasToken) => {
    // The assertion that matters. Either specific answer above could be
    // argued about; `loading` cannot, because the navigator never paints
    // anything over it and no later event is guaranteed to arrive. A launch
    // that reaches this function must leave with a decision.
    expect(statusAtLaunch(hasToken)).not.toBe('loading');
  });

  it('does not consult a cached profile', () => {
    // The token is the evidence of a session; the snapshot only decides
    // whether a name can be drawn before the server answers. Tying the
    // decision to it is what made a missing snapshot — a keychain write that
    // failed, a shape an older build wrote, a sign-in the app was killed
    // moments after — into a launch that waited on the network with the
    // splash screen still up.
    //
    // Expressed as arity rather than as a comment alone: a second parameter
    // appearing here is the change this test exists to object to.
    expect(statusAtLaunch).toHaveLength(1);
  });
});
