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

import {
  DEFAULT_SETTINGS,
  LOCK_DELAYS,
  type AppLockSettings,
  type DeviceAuth,
  type LockDelay,
} from './app-lock';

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
 * Ask the person to prove who they are.
 *
 * `disableDeviceFallback: false` is the whole of the fallback requirement:
 * it lets the system offer the PIN, pattern or password when a fingerprint
 * fails or none is enrolled. Setting it true would mean a wet thumb locks
 * somebody out of their own messages with no way through.
 *
 * Returns whether they passed. A cancel is a failure, not an error — they
 * chose not to, and the app stays locked.
 */
export async function promptUnlock(reason: string): Promise<boolean> {
  try {
    const result = await LocalAuthentication.authenticateAsync({
      promptMessage: reason,
      // Shown on the system sheet's fallback button on the platforms that
      // render one. Left to the system elsewhere.
      fallbackLabel: 'Use PIN',
      disableDeviceFallback: false,
      cancelLabel: 'Cancel',
    });
    return result.success;
  } catch {
    return false;
  }
}

function isDelay(value: unknown): value is LockDelay {
  return typeof value === 'string' && (LOCK_DELAYS as readonly string[]).includes(value);
}

/** Read the settings for this device. Never throws; absent means off. */
export async function loadSettings(): Promise<AppLockSettings> {
  try {
    const raw = await SecureStore.getItemAsync(KEY);
    if (!raw) return DEFAULT_SETTINGS;
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== 'object' || parsed === null) return DEFAULT_SETTINGS;
    const value = parsed as Record<string, unknown>;
    return {
      enabled: value.enabled === true,
      delay: isDelay(value.delay) ? value.delay : DEFAULT_SETTINGS.delay,
      hideNotificationContent: value.hideNotificationContent === true,
    };
  } catch {
    // Unreadable or tampered with. Defaulting to *off* rather than on is
    // deliberate: a corrupt setting that locked somebody out of their own
    // messages, with no way to prove who they are because the app will not
    // open, is unrecoverable without a reinstall.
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
