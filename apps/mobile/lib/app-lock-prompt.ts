/**
 * Asking the phone who this is, and remembering the answer locally.
 *
 * The native half of `app-lock.ts`, kept apart for the reason every other
 * native/pure pair in this app is: `expo-local-authentication` cannot be
 * imported under jest, and the decision worth testing is next door.
 *
 * ## Nothing here reaches the server
 *
 * A lock is a property of a phone, not of an account. Somebody with a
 * locked phone at work and an unlocked tablet at home wants exactly that,
 * and syncing the setting would quietly impose one on the other. It also
 * means the setting survives nothing: a reinstall starts unlocked, which is
 * correct — the lock protects the app on *this* device and a fresh install
 * has nothing in it yet.
 *
 * Stored in `expo-secure-store` rather than async storage. Not because a
 * boolean is a secret, but because the keystore is harder to reach from
 * another app or from adb on a rooted phone, and a setting that says "this
 * app is locked" is exactly the setting somebody tampering would flip.
 */
import * as LocalAuthentication from 'expo-local-authentication';
import * as SecureStore from 'expo-secure-store';
import { Linking, Platform } from 'react-native';

import {
  DEFAULT_SETTINGS,
  parseSettings,
  type AppLockSettings,
  type DeviceAuth,
} from './app-lock';
import { aroundSystemUi } from './system-ui';

const KEY = 'app-lock';

/**
 * What this phone can actually do.
 *
 * Two questions, because they have different answers and the difference
 * matters. `hasHardwareAsync` plus `isEnrolledAsync` says whether
 * biometrics are usable; `getEnrolledLevelAsync` says whether there is any
 * screen lock at all. A phone with a PIN and no fingerprint is perfectly
 * able to authenticate, and treating it as incapable would deny the feature
 * to anybody who has not set up a fingerprint.
 */
export async function deviceAuth(): Promise<DeviceAuth> {
  try {
    const [hardware, enrolled, level] = await Promise.all([
      LocalAuthentication.hasHardwareAsync(),
      LocalAuthentication.isEnrolledAsync(),
      LocalAuthentication.getEnrolledLevelAsync(),
    ]);
    if (hardware && enrolled) return 'biometric';
    if (level !== LocalAuthentication.SecurityLevel.NONE) return 'passcode';
    return 'none';
  } catch {
    // The module is unavailable — Expo Go, or a build without it. Reporting
    // "none" keeps the toggle off and shows the explanation, which is the
    // honest outcome: this build cannot lock.
    return 'none';
  }
}

/**
 * How long to wait for the system sheet to answer before assuming it never
 * appeared.
 *
 * There is a real case where `authenticateAsync` never settles, and it is the
 * common one rather than an edge: Android's `BiometricPrompt` needs a resumed
 * activity, and the moment this is most likely to be asked is the moment the
 * activity is least likely to be resumed — the app being reopened straight
 * off the keyguard, with `AppState` already reporting `active` while the
 * window is still being handed back.
 *
 * The prompt is then requested, never shown, and no callback ever arrives.
 * Nothing rejects, so a `finally` never runs and the button spins for ever —
 * and because `unlock` refuses to re-enter while it believes a prompt is up,
 * tapping Unlock does nothing either. The app is unopenable until it is
 * force-stopped.
 *
 * Eight seconds: longer than any real person takes to touch a sensor they
 * are already looking at, short enough to recover inside one attempt.
 */
export const PROMPT_TIMEOUT_MS = 8_000;

/**
 * What came back from asking.
 *
 * `no-answer` is the third outcome and the reason this is not a boolean. It
 * is not a refusal — nobody said no — so it must not be treated as one: a
 * refusal leaves the app locked and waits for the person, while no answer
 * means the prompt never reached them and something has to try again.
 */
export type UnlockOutcome = 'passed' | 'refused' | 'no-answer';

/**
 * Ask the person to prove who they are.
 *
 * `disableDeviceFallback: false` is the whole of the fallback requirement:
 * it lets the system offer the PIN, pattern or password when a fingerprint
 * fails or none is enrolled. Setting it true would mean a wet thumb locks
 * somebody out of their own messages with no way through.
 *
 * A cancel is `refused`, not an error — they chose not to, and the app stays
 * locked.
 */
export async function promptUnlock(reason: string): Promise<UnlockOutcome> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    const answer = await Promise.race([
      LocalAuthentication.authenticateAsync({
        promptMessage: reason,
        // Shown on the system sheet's fallback button on the platforms that
        // render one. Left to the system elsewhere.
        fallbackLabel: 'Use PIN',
        disableDeviceFallback: false,
        cancelLabel: 'Cancel',
      }),
      new Promise<'timeout'>((resolve) => {
        timer = setTimeout(() => resolve('timeout'), PROMPT_TIMEOUT_MS);
      }),
    ]);

    if (answer === 'timeout') {
      // Tell the native side to let go. Without this the un-shown prompt is
      // still pending, and the next `authenticateAsync` is rejected as a
      // concurrent request — so the retry fails for a reason that looks
      // nothing like the original problem.
      await LocalAuthentication.cancelAuthenticate().catch(() => {});
      // eslint-disable-next-line no-console
      console.warn('[app-lock] the unlock prompt never answered; will retry');
      return 'no-answer';
    }

    return answer.success ? 'passed' : 'refused';
  } catch (error) {
    // eslint-disable-next-line no-console
    console.warn(`[app-lock] unlock prompt failed: ${String(error)}`);
    // An exception *is* an answer: the platform refused the request rather
    // than losing it, so a retry on the next resume is the right move.
    return 'no-answer';
  } finally {
    if (timer !== undefined) clearTimeout(timer);
  }
}

/**
 * Read the settings for this device. Never throws.
 *
 * The parsing, the migration from the old shape and the defaults all live in
 * `app-lock.ts`, so they can be tested without a keystore. This is the half
 * that touches the device.
 */
export async function loadSettings(): Promise<AppLockSettings> {
  try {
    return parseSettings(await SecureStore.getItemAsync(KEY));
  } catch {
    return DEFAULT_SETTINGS;
  }
}

export async function saveSettings(settings: AppLockSettings): Promise<void> {
  try {
    await SecureStore.setItemAsync(KEY, JSON.stringify(settings));
  } catch {
    // Nowhere useful to report it from. The caller has already updated the
    // screen, and the next launch reads whatever did land.
  }
}

/**
 * Open the phone's own security settings.
 *
 * Where somebody goes to add the screen lock this feature needs. Not the
 * app's settings page — that has no screen-lock option on it, and sending
 * somebody there to look for one is worse than not offering the button.
 *
 * `sendIntent` is Android-only and the action is the one every OEM honours.
 * Falling back to the app's own settings rather than failing silently: it is
 * one more tap from there on most phones, and a button that does nothing is
 * the worst outcome.
 */
export async function openSecuritySettings(): Promise<void> {
  try {
    if (Platform.OS === 'android') {
      await aroundSystemUi(
        () => Linking.sendIntent('android.settings.SECURITY_SETTINGS'),
        'security-settings',
      );
      return;
    }
    await aroundSystemUi(() => Linking.openSettings(), 'app-settings');
  } catch {
    try {
      await aroundSystemUi(() => Linking.openSettings(), 'app-settings');
    } catch {
      // Nothing left to try. The explanation on screen still names what to
      // go and do.
    }
  }
}
