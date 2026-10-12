/**
 * Where a launch lands, and the asymmetry that stranded people on a blank
 * screen.
 *
 * The two rules this replaces looked symmetric and were not:
 *
 *     anonymous     && !inAuthGroup  -> sign-in
 *     authenticated &&  inAuthGroup  -> chats
 *
 * One says "anywhere outside the auth group", the other "only inside it".
 * A signed-in person on `index` — the only route in the app that is in
 * neither group, and where every cold start begins — matched neither, and
 * stayed on a route that renders an empty View because it was written back
 * when the splash screen was still covering it.
 *
 * Two fixes interacted to produce that. Making the launch resolve from the
 * keychain rather than the network cured a blank screen caused by the
 * splash never lifting, and in doing so uncovered a route that was only
 * ever meant to be behind it. The sign-in path was unaffected throughout,
 * which is exactly why a fresh install looked healthy and the *second*
 * launch did not.
 */

import { landingFor } from '../session';

describe('a signed-in launch', () => {
  it('goes to the app from the entry route', () => {
    // The regression. `index` is where every cold start begins, and it
    // draws nothing: before this, an authenticated person stopped here.
    expect(landingFor('authenticated', 'index')).toBe('/(app)/chats');
  });

  it('goes to the app from the sign-in screen', () => {
    // The case that always worked, which is why the bug hid: signing in
    // happens inside `(auth)`, so the redirect fired and the first launch
    // after install looked perfect.
    expect(landingFor('authenticated', '(auth)')).toBe('/(app)/chats');
  });

  it('goes to the app from nowhere in particular', () => {
    expect(landingFor('authenticated', undefined)).toBe('/(app)/chats');
  });

  it('stays put once it is in the app', () => {
    // Without this it would replace on every render, and a navigator that
    // replaces itself endlessly is its own kind of frozen screen.
    expect(landingFor('authenticated', '(app)')).toBeNull();
  });
});

describe('a signed-out launch', () => {
  it('goes to sign-in from the entry route', () => {
    expect(landingFor('anonymous', 'index')).toBe('/(auth)/sign-in');
  });

  it('goes to sign-in from inside the app', () => {
    expect(landingFor('anonymous', '(app)')).toBe('/(auth)/sign-in');
  });

  it('stays put once it is at sign-in', () => {
    expect(landingFor('anonymous', '(auth)')).toBeNull();
  });
});

describe('before the session is known', () => {
  it.each(['index', '(app)', '(auth)', undefined])('stays put at %s', (group) => {
    // The splash is still up here. Navigating now would decide the
    // question before it has been answered, and land somebody on sign-in
    // a frame before their session resolves.
    expect(landingFor('loading', group)).toBeNull();
  });
});

describe('the two rules are mirrors', () => {
  it('neither status is ever stranded outside its own group', () => {
    // The property the old code broke. For every place a launch can begin,
    // a decided session must either be told where to go or already be
    // somewhere it belongs — never neither.
    for (const group of ['index', '(app)', '(auth)', undefined]) {
      for (const status of ['authenticated', 'anonymous'] as const) {
        const landing = landingFor(status, group);
        const home = status === 'authenticated' ? '(app)' : '(auth)';
        const settled = group === home;
        expect(landing === null).toBe(settled);
      }
    }
  });
});
