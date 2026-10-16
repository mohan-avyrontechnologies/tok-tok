/**
 * When the app should ask who you are before showing anything.
 *
 * Pure on purpose — no native import, no storage, no clock of its own. The
 * decision is small and the consequences of getting it wrong are
 * asymmetric: too eager and somebody is challenged every time they glance
 * at a notification, too slack and a phone left on a desk shows a work
 * conversation to whoever picks it up. Neither failure announces itself,
 * and neither is reproducible by hand without waiting five minutes.
 *
 * Asking the platform lives next door in `app-lock-prompt.ts`, which cannot
 * be loaded in the test environment.
 *
 * ## The lock is not optional any more
 *
 * There is no `enabled`. Every return from the background asks, and the only
 * choice left is how patient it is. That removes a whole class of failure
 * along with the toggle: a setting that could be off could also be *silently*
 * off, which is what happened — see `app-lock-context.tsx` for the write that
 * kept saving the defaults over it.
 *
 * It also fixes what "survives a reinstall" can mean. Nothing in
 * `expo-secure-store` outlives an uninstall, so a stored "on" could never
 * have survived one. A mandatory default does: a fresh install is locked
 * because locked is the only state there is.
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
export type LockDelay = 'immediately' | '1m' | '5m';

export const LOCK_DELAYS: readonly LockDelay[] = ['immediately', '1m', '5m'];

/**
 * The floor under every grace period, including "immediately".
 *
 * "Immediately" meant zero, and zero was wrong in a way that made the app
 * unusable: every system screen the app opens for itself — a permission
 * prompt, a file picker, the camera, a share sheet — takes the app out of
 * `active` and brings it back a second or two later. With no floor, each of
 * those round trips locked the app, so recording and uploading a document
 * were impossible.
 *
 * Five seconds is longer than any of those round trips when the person
 * answers at once, and far shorter than deliberately leaving. It is a
 * backstop rather than the mechanism: `expectingSystemUi` below is what
 * actually recognises the app's own dialogs, and this is what covers the ones
 * it has not been told about.
 */
export const MIN_GRACE_MS = 5_000;

const GRACE_MS: Record<LockDelay, number> = {
  immediately: 0,
  '1m': 60_000,
  '5m': 5 * 60_000,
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
  }
}

export interface AppLockSettings {
  delay: LockDelay;
  /** Whether message text should be kept off the phone's lock screen. */
  hideNotificationContent: boolean;
}

/**
 * Locked immediately, and message text off the lock screen.
 *
 * Both defaults are the cautious ones, which is a change in direction:
 * `hideNotificationContent` used to default off so that notifications looked
 * normal out of the box. On a product whose notifications quote work
 * messages by name, the normal-looking default was the wrong one.
 */
export const DEFAULT_SETTINGS: AppLockSettings = {
  delay: 'immediately',
  hideNotificationContent: true,
};

/**
 * Whether returning to the app now should require unlocking.
 *
 * @param leftAt When the app last went to the background, or null when it
 *   has not — a cold start, or a process the system killed while it was
 *   away. Null locks, deliberately: the alternative is that killing the app
 *   is a way past the lock, which is the easiest thing in the world to do
 *   by accident and the first thing anybody would try on purpose.
 * @param now Passed in rather than read, so a five-minute rule can be
 *   tested in a millisecond.
 */
export function shouldLock(
  settings: AppLockSettings,
  leftAt: number | null,
  now: number,
): boolean {
  if (leftAt === null) return true;

  const away = now - leftAt;
  // A clock that went backwards — a timezone change, an NTP correction,
  // somebody setting the date by hand — produces a negative interval. Read
  // as "no time has passed" it would hold the app open indefinitely, so it
  // is read as "unknown", which locks.
  if (away < 0) return true;

  return away >= graceMs(settings.delay);
}

/**
 * The grace period in milliseconds, for anything that needs to show it.
 *
 * Never below the floor. Applied here rather than at the call sites so there
 * is one answer to "how long is the grace" and no path can read zero.
 */
export function graceMs(delay: LockDelay): number {
  return Math.max(GRACE_MS[delay], MIN_GRACE_MS);
}

/**
 * Whether returning from wherever the app just went should lock it.
 *
 * The whole rule, in one function, because the old version of it was spread
 * across an `AppState` listener and a render and got the central case wrong:
 * it could not tell the person leaving Tok-Tok from Tok-Tok opening a system
 * screen *for* them.
 *
 * Those two look identical to `AppState`. A microphone prompt, a document
 * picker, the camera and a share sheet all move the app out of `active` and
 * back a moment later, and treating each as a departure locked the app on
 * every one of them — which made recording and uploading impossible rather
 * than merely annoying.
 *
 * So there are two defences and they are different in kind. `systemUi` is the
 * app saying "this was me": set around every launch the app makes itself, and
 * believed. The grace floor is what catches the launches nobody has thought
 * to flag yet.
 */
export function locksOnReturn(input: {
  settings: AppLockSettings;
  /** When the app left `active`, or null if it never has. */
  leftAt: number | null;
  now: number;
  /**
   * Whether the app was expecting a system screen when it left.
   *
   * True means this was our own dialog and is not a departure at all,
   * however long it took — somebody can sit on a permission prompt for a
   * minute, and coming back to a locked app would be the same bug with a
   * longer fuse.
   */
  systemUi: boolean;
}): boolean {
  if (input.systemUi) return false;
  return shouldLock(input.settings, input.leftAt, input.now);
}

/**
 * What the device can do, as far as this feature is concerned.
 *
 * Three states and not two. "Has a fingerprint enrolled" and "has any
 * screen lock at all" are different questions, and the gap between them is
 * where the confusing failure lives: a phone with a PIN but no fingerprint
 * can still authenticate, and refusing to offer the feature there would be
 * wrong. A phone with no screen lock at all cannot.
 */
export type DeviceAuth =
  /** Biometrics enrolled — fingerprint, face, whatever this phone has. */
  | 'biometric'
  /** No biometrics, but a PIN, pattern or password is set. */
  | 'passcode'
  /** Nothing at all. The feature cannot work and has to say so. */
  | 'none';

export function canLock(auth: DeviceAuth): boolean {
  return auth !== 'none';
}

/** What to tell somebody whose phone has no screen lock. */
export const NO_DEVICE_LOCK_MESSAGE =
  'Tok-Tok locks itself with your phone’s screen lock, and this phone does not have one. Add a PIN, pattern, password or fingerprint in your phone’s settings to turn the lock on.';

/**
 * Whether the recent-apps preview should be blanked right now.
 *
 * Answered at a different moment from `shouldLock`: the preview is captured
 * as the app *leaves*, so there is no point asking after it has gone. Now
 * that the lock is mandatory the answer is yes whenever the phone is capable
 * of locking at all — a grace period protects nothing if the chat list is
 * legible in the switcher throughout it.
 *
 * It is false on a phone with no screen lock, because there is no lock to
 * protect: blanking the switcher there would cost the person the preview and
 * buy them nothing.
 */
export function shouldHideFromRecents(canLockNow: boolean): boolean {
  return canLockNow;
}

function isDelay(value: unknown): value is LockDelay {
  return typeof value === 'string' && (LOCK_DELAYS as readonly string[]).includes(value);
}

/**
 * The stored delay, including the one that no longer exists.
 *
 * `15m` was dropped when the options became immediately, one and five.
 * Mapped to `5m` rather than to the default: somebody who chose the longest
 * grace there was wanted the longest grace, and handing them "immediately"
 * would be the app getting stricter without being asked.
 */
export function migrateDelay(stored: unknown): LockDelay {
  if (stored === '15m') return '5m';
  return isDelay(stored) ? stored : DEFAULT_SETTINGS.delay;
}

/**
 * Make sense of whatever is in the keystore.
 *
 * Pure, so the two shapes can be tested without a device. Anything stored by
 * a build from before the lock became mandatory carries an `enabled` flag and
 * may carry a `15m` delay; `enabled` is ignored because there is nothing it
 * could mean now, and the delay is migrated rather than reset.
 *
 * Unreadable, absent or tampered with all give the defaults, and the defaults
 * now *lock*. That is the reverse of what this used to do: the old reasoning
 * was that a corrupt setting locking somebody out with no way to prove who
 * they are is unrecoverable. It no longer is — the credential is the phone's
 * own, and a phone without one gets the `unavailable` screen and a way past
 * rather than a wall.
 */
export function parseSettings(raw: string | null | undefined): AppLockSettings {
  if (!raw) return DEFAULT_SETTINGS;

  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return DEFAULT_SETTINGS;
  }
  if (typeof parsed !== 'object' || parsed === null) return DEFAULT_SETTINGS;

  const value = parsed as Record<string, unknown>;
  return {
    delay: migrateDelay(value.delay),
    // `!== false` rather than `=== true`: the default is on now, so only an
    // explicit refusal turns it off. A record written before this field
    // existed reads as on, which is the direction to be wrong in.
    hideNotificationContent: value.hideNotificationContent !== false,
  };
}

/**
 * What the gate should put on screen.
 *
 * The whole decision in one pure function, because it has five inputs that
 * interact and every wrong combination is either a leak or somebody locked
 * out of their own app. `app-lock-gate.tsx` renders the answer and owns none
 * of the reasoning.
 */
export type GateState =
  /** Still asking the keystore and the platform. Covered, not open. */
  | 'checking'
  /** Locked. Prompt, and keep the app covered until it passes. */
  | 'locked'
  /**
   * The phone has no screen lock, so there is nothing to unlock with.
   *
   * Its own state rather than "open" or "locked" because it needs its own
   * screen: an explanation, a way to the phone's settings, and a way past
   * for somebody who will not set one. Locking here with no way through
   * would be an app nobody can open.
   */
  | 'unavailable'
  /** Open. */
  | 'open';

export interface GateInput {
  /** False while the stored settings are still being read. */
  ready: boolean;
  /** What the platform reported, or null while that is still in flight. */
  auth: DeviceAuth | null;
  settings: AppLockSettings;
  /** When the app last went to the background. Null on a cold start. */
  leftAt: number | null;
  now: number;
  /** Whether the device unlock has already been passed this session. */
  unlocked: boolean;
  /**
   * Whether this launch has been let past without a lock.
   *
   * Deliberately not stored anywhere. "Re-checked each launch" is the whole
   * point: somebody who adds a PIN later should be locked from then on
   * without having to find a setting, and somebody who declines should be
   * asked again next time rather than never.
   */
  skippedThisLaunch: boolean;
}

export function gateState(input: GateInput): GateState {
  // Covered until both answers are in. Showing the chat list for one frame
  // and then covering it is the exact leak this feature exists to prevent,
  // and that frame is what a screenshot catches.
  if (!input.ready || input.auth === null) return 'checking';

  if (!canLock(input.auth)) {
    // Checked before `unlocked`, so that adding a PIN mid-session starts
    // locking rather than waiting for the app to be restarted.
    return input.skippedThisLaunch ? 'open' : 'unavailable';
  }

  if (input.unlocked) return 'open';

  return shouldLock(input.settings, input.leftAt, input.now) ? 'locked' : 'open';
}

/**
 * Whether it is safe to raise the system unlock prompt right now.
 *
 * Its own function, and pure, because getting this wrong is not a cosmetic
 * bug — it is an app that cannot be opened.
 *
 * Android's `BiometricPrompt` needs a resumed activity. The gate asked for
 * one the instant it decided the app was locked, which is precisely the
 * frame the activity is least likely to be resumed: reopening straight off
 * the keyguard reports `AppState` as `active` while the window is still
 * being handed back. The prompt was requested, never shown, and never called
 * back — so the promise never settled, the "asking" flag never cleared, the
 * Unlock button spun for ever, and the re-entry guard made every tap a
 * no-op.
 *
 * Three conditions, all of them necessary:
 *
 * - the gate actually wants a prompt;
 * - nothing is already waiting on one, because a second request while one is
 *   pending is rejected by the platform;
 * - the app is `active`. Not `inactive`, which on Android is the state a
 *   half-resumed activity reports, and which is exactly the case that
 *   produced the hang.
 */
export function canPromptNow(input: {
  gate: GateState;
  appState: 'active' | 'inactive' | 'background' | string;
  asking: boolean;
}): boolean {
  if (input.gate !== 'locked') return false;
  if (input.asking) return false;
  return input.appState === 'active';
}
