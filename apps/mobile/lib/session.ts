/**
 * Where the two tokens live on a device.
 *
 * The split mirrors the web app's reasoning, with one difference that matters:
 * the browser keeps the refresh token in an httpOnly cookie precisely so page
 * JavaScript cannot read it. An app has no such thing, so the refresh token
 * goes to the platform keychain — Keystore on Android — via expo-secure-store.
 * That is encrypted at rest and scoped to this app, which is the closest
 * equivalent available.
 *
 * The access token stays in a module variable, exactly as on web. It lives
 * fifteen minutes and is replaced silently; writing it to disk would widen the
 * blast radius of a compromised device for no benefit.
 *
 * Alongside them sits the gate. Launch used to hold the splash screen until
 * the server said who you were, which meant the app opened as slowly as the
 * server woke — up to a minute, on the plan this ran on then. The API no
 * longer sleeps, which shortens the wait without changing the argument:
 * the launch still must not depend on a network call at all.
 * Now the app opens immediately and the *requests* wait here instead. A
 * person looking at their chat list while it fills in is in a far better
 * place than a person looking at a logo, even when both wait the same
 * number of milliseconds.
 */
import * as SecureStore from 'expo-secure-store';

const REFRESH_KEY = 'toktok.refresh_token';
// The signed-in person, as the server last described them. Not a secret, but
// stored beside the token so the two are written, read and cleared together —
// a profile that outlived its session would be worse than no profile at all.
const USER_KEY = 'toktok.user';

let accessToken: string | null = null;

// Closed until the first refresh of this launch settles, either way. Requests
// that start before then wait on it rather than going out unauthenticated and
// coming back 401.
let openGate: () => void = () => {};
let gateOpen = false;
const gate = new Promise<void>((resolve) => {
  openGate = resolve;
});

/** Let waiting requests through. Safe to call more than once. */
export function openSessionGate(): void {
  gateOpen = true;
  openGate();
}

/**
 * When the access token stops being accepted, as a wall-clock instant.
 *
 * `null` means unknown, which is treated as "do not second-guess it" rather
 * than as expired — a token with no known expiry is what a signed-in session
 * restored from an older build looks like, and refusing to send it would sign
 * that person out for nothing.
 */
let expiresAt: number | null = null;

/**
 * How long before the stated expiry a token stops being reused.
 *
 * Covers the round trip and any clock skew between phone and server. Thirty
 * seconds out of a fifteen-minute life.
 */
const EXPIRY_MARGIN_MS = 30_000;

/**
 * What to call when the token has aged out. Registered by `AuthProvider`.
 *
 * A function rather than an import because the refresh lives in the provider,
 * where the session state it has to update also lives — and a module that the
 * provider imports cannot import the provider back.
 */
let refresher: (() => Promise<boolean>) | null = null;

export function setTokenRefresher(fn: (() => Promise<boolean>) | null): void {
  refresher = fn;
}

export async function getAccessToken(): Promise<string | null> {
  // The check keeps the common case synchronous in spirit: after launch this
  // never awaits anything.
  if (!gateOpen) await gate;

  // Renew on the way out, not on a timer.
  //
  // `AuthProvider` also schedules a `setTimeout` for shortly before expiry,
  // and that is the right thing while the app is awake. It is not enough:
  // React Native throttles timers in the background and the operating system
  // stops them outright once the device sleeps. A phone face-down through a
  // twenty-minute meeting fires nothing, wakes with a token that died ten
  // minutes ago, and spends it on the first request — which is the upload of
  // the recording it just spent twenty minutes making.
  //
  // The refresh is single-flight in the provider, so twenty requests waking
  // together produce one refresh and all twenty wait on it.
  if (refresher && expiresAt !== null && Date.now() >= expiresAt - EXPIRY_MARGIN_MS) {
    // Deliberately not checking the result. A failed refresh has already
    // cleared the session, so `accessToken` is null and the request goes out
    // unauthenticated to be answered with the 401 that is now the truth.
    await refresher();
  }

  return accessToken;
}

/** The token as it stands, without waiting. For callers that cannot await. */
export function peekAccessToken(): string | null {
  return accessToken;
}

/**
 * @param token The access token, or `null` when signing out.
 * @param expiresInSeconds Its lifetime as the server stated it. Omitted, the
 *   expiry becomes unknown and the token is used until something rejects it.
 */
export function setAccessToken(token: string | null, expiresInSeconds?: number): void {
  accessToken = token;
  expiresAt =
    token && expiresInSeconds ? Date.now() + expiresInSeconds * 1000 : null;
}

export async function getRefreshToken(): Promise<string | null> {
  try {
    return await SecureStore.getItemAsync(REFRESH_KEY);
  } catch {
    // A keychain read can fail on a device whose secure hardware is in a bad
    // state. Treat it as "no stored session" and make the user sign in again,
    // rather than crashing on launch with nothing they can act on.
    return null;
  }
}

export async function setRefreshToken(token: string | null): Promise<void> {
  try {
    if (token === null) {
      await SecureStore.deleteItemAsync(REFRESH_KEY);
      return;
    }
    await SecureStore.setItemAsync(REFRESH_KEY, token, {
      // The token should survive a reboot without the user unlocking first,
      // so a notification tap can open straight into a signed-in app.
      keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK,
    });
  } catch {
    // Failing to persist means this session ends when the app does. That is
    // a degraded experience, not a broken one, and it is not worth losing a
    // successful sign-in over.
  }
}

/** The last known profile, for painting the app before the server answers. */
export async function getStoredUser<T>(): Promise<T | null> {
  try {
    const raw = await SecureStore.getItemAsync(USER_KEY);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    // Unreadable or not valid JSON from an older build. Treated as absent:
    // the refresh that follows will replace it within a second anyway.
    return null;
  }
}

export async function setStoredUser(user: unknown | null): Promise<void> {
  try {
    if (user === null) {
      await SecureStore.deleteItemAsync(USER_KEY);
      return;
    }
    await SecureStore.setItemAsync(USER_KEY, JSON.stringify(user), {
      keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK,
    });
  } catch {
    // Same trade as the token: a snapshot that failed to save costs one
    // slower launch, and is not worth failing a sign-in over.
  }
}

export async function clearStoredSession(): Promise<void> {
  accessToken = null;
  await setRefreshToken(null);
  await setStoredUser(null);
}

/**
 * What a cold start should paint, decided before any network call.
 *
 * Pure, and separated out because getting it wrong is invisible in review
 * and total on a phone: the navigator holds the splash screen while the
 * status is `loading`, so any launch that fails to leave that state is a
 * blank screen with no error, no log and no way out but clearing the app's
 * data.
 *
 * The rule is that a stored refresh token *is* the evidence of a session.
 * The cached profile is an optimisation on top — it decides whether a name
 * and a chat list can be drawn before the server answers, and nothing more.
 * Treating it as part of the decision is what broke: a token present with no
 * snapshot left the launch waiting on `refresh()`, and `refresh()` has no
 * deadline, so on a free-tier instance that had gone to sleep the app sat
 * blank for the length of a cold start.
 *
 * A snapshot goes missing for ordinary reasons — it is written unawaited
 * after sign-in and the app may be killed first, the keychain write may have
 * failed, an older build may have stored a shape this one cannot parse. None
 * of those mean "not signed in", and none of them should cost a launch.
 *
 * If the token turns out to be dead, `refresh()` clears the session and the
 * status becomes `anonymous` a moment later. Showing the app briefly and
 * then returning to sign-in is the right way round: it is the rare case, and
 * it is visibly *something* rather than nothing.
 */
export function statusAtLaunch(hasRefreshToken: boolean): 'authenticated' | 'anonymous' {
  return hasRefreshToken ? 'authenticated' : 'anonymous';
}


/**
 * Where a launch should land, given who this is and where they already are.
 *
 * Pure, and extracted because the two rules it replaces were asymmetric in
 * a way that read as deliberate and was not:
 *
 *     if (anonymous     && !inAuthGroup) -> sign-in
 *     if (authenticated &&  inAuthGroup) -> chats
 *
 * The first says "anywhere outside the auth group"; the second says "only
 * inside it". So a signed-in person sitting anywhere that is neither group
 * — which on a cold start is `index`, the only route outside both — matched
 * nothing and stayed there. `index` renders an empty coloured View, because
 * it was written when the splash screen was still up at that moment.
 *
 * It no longer is. Making the launch resolve from the keychain instead of
 * from the network fixed a blank screen and created this one: the splash now
 * hides in milliseconds, uncovering a route that was only ever meant to be
 * behind it. The sign-in path kept working throughout, which is why a fresh
 * install looked fine and only the second launch broke.
 *
 * Returns null for "stay put".
 */
export function landingFor(
  status: 'loading' | 'authenticated' | 'anonymous',
  group: string | undefined,
): '/(auth)/sign-in' | '/(app)/chats' | null {
  if (status === 'loading') return null;
  if (status === 'anonymous') {
    return group === '(auth)' ? null : '/(auth)/sign-in';
  }
  // The mirror of the line above, which is the whole fix. Anywhere that is
  // not the app is somewhere a signed-in person should not be sitting.
  return group === '(app)' ? null : '/(app)/chats';
}
