/**
 * When the app should ask who you are before showing anything.
 *
 * Pure on purpose — no native import, no storage, no clock of its own. The
 * decision is small and the consequences of getting it wrong are
 * asymmetric: too eager and somebody is challenged every time they glance
 * at a notification, too slack and a phone left on a desk shows a work
 * conversation to whoever picks it up. Neither failure announces itself,
 * and neither is reproducible by hand without waiting fifteen minutes.
 *
 * Asking the platform lives next door in `app-lock-prompt.ts`, which cannot
 * be loaded in the test environment.
 *
 * ## Why the state is a timestamp and not a timer
 *
 * A countdown started on background does not survive the process being
 * killed, and Android kills backgrounded apps constantly — which is exactly
 * when a lock matters most. So nothing counts down. The moment of leaving
 * is written down, and on return the elapsed time is compared against the
 * grace period. A phone that was killed and relaunched has no recorded
 * moment at all, which reads as "locked", which is the safe answer.
 */

/** How long the app may sit in the background before it locks. */
export type LockDelay = 'immediately' | '1m' | '5m' | '15m';

export const LOCK_DELAYS: readonly LockDelay[] = ['immediately', '1m', '5m', '15m'];

const GRACE_MS: Record<LockDelay, number> = {
  immediately: 0,
  '1m': 60_000,
  '5m': 5 * 60_000,
  '15m': 15 * 60_000,
};

/** What each option says on the settings screen. */
export function lockDelayLabel(delay: LockDelay): string {
  switch (delay) {
    case 'immediately':
      return 'Immediately';
    case '1m':
      return 'After 1 minute';
    case '5m':
      return 'After 5 minutes';
    case '15m':
      return 'After 15 minutes';
  }
}

export interface AppLockSettings {
  enabled: boolean;
  delay: LockDelay;
  /** Whether message text should be kept off the phone's lock screen. */
  hideNotificationContent: boolean;
}

export const DEFAULT_SETTINGS: AppLockSettings = {
  enabled: false,
  delay: 'immediately',
  hideNotificationContent: false,
};

/**
 * Whether returning to the app now should require unlocking.
 *
 * @param leftAt When the app last went to the background, or null when it
 *   has not — a cold start, or a process the system killed while it was
 *   away. Null locks, deliberately: the alternative is that killing the app
 *   is a way past the lock, which is the easiest thing in the world to do
 *   by accident and the first thing anybody would try on purpose.
 * @param now Passed in rather than read, so a fifteen-minute rule can be
 *   tested in a millisecond.
 */
export function shouldLock(
  settings: AppLockSettings,
  leftAt: number | null,
  now: number,
): boolean {
  if (!settings.enabled) return false;
  if (leftAt === null) return true;

  const away = now - leftAt;
  // A clock that went backwards — a timezone change, an NTP correction,
  // somebody setting the date by hand — produces a negative interval. Read
  // as "no time has passed" it would hold the app open indefinitely, so it
  // is read as "unknown", which locks.
  if (away < 0) return true;

  return away >= GRACE_MS[settings.delay];
}

/** The grace period in milliseconds, for anything that needs to show it. */
export function graceMs(delay: LockDelay): number {
  return GRACE_MS[delay];
}

/**
 * What the device can do, as far as this feature is concerned.
 *
 * Three states and not two. "Has a fingerprint enrolled" and "has any
 * screen lock at all" are different questions, and the gap between them is
 * where the confusing failure lives: a phone with a PIN but no fingerprint
 * can still authenticate, and refusing to offer the feature there would be
 * wrong. A phone with no screen lock at all cannot, and offering it there
 * produces a toggle that turns itself off with no explanation.
 */
export type DeviceAuth =
  /** Biometrics enrolled — fingerprint, face, whatever this phone has. */
  | 'biometric'
  /** No biometrics, but a PIN, pattern or password is set. */
  | 'passcode'
  /** Nothing at all. The feature cannot work and should say so. */
  | 'none';

export function canLock(auth: DeviceAuth): boolean {
  return auth !== 'none';
}

/**
 * What to tell somebody whose phone has no screen lock.
 *
 * Names the thing to go and do, and does not pretend the app can fix it.
 * The toggle stays off rather than turning itself off a moment after being
 * switched on, which reads as a bug.
 */
export const NO_DEVICE_LOCK_MESSAGE =
  'Your phone has no screen lock set, so Tok-Tok cannot use it. Add a PIN, pattern, password or fingerprint in your phone’s settings, then come back.';

/**
 * Whether the recent-apps preview should be suppressed right now.
 *
 * Separate from `shouldLock` because it is answered at a different moment:
 * the preview is captured as the app *leaves*, so there is no point asking
 * after it has gone. If the lock is on at all, the snapshot has to be
 * blank — a five-minute grace period protects nothing if the chat list is
 * legible in the switcher the whole time.
 */
export function shouldHideFromRecents(settings: AppLockSettings): boolean {
  return settings.enabled;
}
