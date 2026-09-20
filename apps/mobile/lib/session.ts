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
 */
import * as SecureStore from 'expo-secure-store';

const REFRESH_KEY = 'toktok.refresh_token';

let accessToken: string | null = null;

export function getAccessToken(): string | null {
  return accessToken;
}

export function setAccessToken(token: string | null): void {
  accessToken = token;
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

export async function clearStoredSession(): Promise<void> {
  accessToken = null;
  await setRefreshToken(null);
}
