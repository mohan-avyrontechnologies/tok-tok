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

/**
 * What this phone has chosen, which is now one thing.
 *
 * `delay` is gone. It offered immediately, one minute and five, and the
 * behaviour is fixed instead: leaving Tok-Tok and coming back asks for the
 * device unlock, every time, the way a payments app does.
 *
 * A grace period was the wrong shape for this. The question it answered —
 * "how long may the app sit unlocked in the background" — is not a question
 * somebody with a reason to lock their messages wants a slider for, and the
 * one real need it was covering was never about time at all. The app's own
 * system screens take it out of `active` and bring it back, and those are
 * recognised by `expectingSystemUi` rather than waited out. That is a
 * mechanism, not a preference, and it is not on this screen.
 */
export interface AppLockSettings {
  /** Whether message text should be kept off the phone's lock screen. */
  hideNotificationContent: boolean;
}

/**
 * Message text off the lock screen.
 *
 * The cautious default, which was a change in direction:
 * `hideNotificationContent` used to default off so notifications looked
 * normal out of the box. On a product whose notifications quote work
 * messages by name, the normal-looking default was the wrong one.
 */
export const DEFAULT_SETTINGS: AppLockSettings = {
  hideNotificationContent: true,
};

/**
 * Whether returning from wherever the app just went should lock it.
 *
 * Two inputs and no clock. The behaviour is fixed, so the only question left
 * is whether the app actually left.
 *
 * `AppState` cannot answer that on its own, and that is the whole difficulty
 * of this feature. Pressing Home and being shown Android's permission dialog
 * are the same event; treating the second as the first locked the app on
 * every permission prompt, picker and camera launch, which made recording
 * and uploading impossible.
 *
 * So `systemUi` is the app saying "this was me". It is set around every
 * launch Tok-Tok makes itself and believed for as long as the dialog is up —
 * somebody can sit on a permission prompt for a minute, and coming back to a
 * locked app would be the same bug with a longer fuse.
 *
 * There is no grace period. It was a setting with three values, then a floor
 * under all of them, and both were the wrong shape: "how long may my
 * messages sit unlocked in the background" is not a question somebody with a
 * reason to lock them wants a slider for, and the one real need it covered
 * was never about elapsed time at all.
 */
export function locksOnReturn(input: {
  /**
   * When the app left `active`, or null if it did not really leave.
   *
   * Null covers two cases that want the same answer here: nothing has
   * happened yet, and the departure was one of the app's own system screens,
   * which `AppLockGate` records as no departure at all.
   */
  leftAt: number | null;
  /** Whether the app was expecting a system screen when it left. */
  systemUi: boolean;
}): boolean {
  if (input.systemUi) return false;
  return input.leftAt !== null;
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

/** Why screen capture is being blocked, for the log line and for tests. */
export type CaptureBlock = 'sensitive-screen' | 'locked' | 'leaving' | null;

/**
 * Whether to block screen capture right now, and why.
 *
 * ## What this replaces, and why it had to change
 *
 * This used to be `shouldHideFromRecents(canLockNow)` — true whenever the
 * phone was *capable* of locking, which is to say always, on every phone with
 * a PIN. `preventScreenCaptureAsync` sets Android's `FLAG_SECURE`, and
 * `FLAG_SECURE` blanks the recents snapshot *and* blocks screenshots. The
 * first was wanted and the second came along with it, so nobody could take a
 * screenshot of anything in Tok-Tok, ever. Reported as a bug, and it is one:
 * a person cannot send a picture of their own chat to the person they are
 * talking about it with.
 *
 * So the question is now asked per moment rather than per phone, and it has
 * three answers that are each about something real:
 *
 * `sensitive-screen` — a mounted screen asked for it. The explicit opt-in, so
 * that a screen which genuinely should not be photographed can say so without
 * the whole app paying for it. See `secure-display.ts`.
 *
 * `locked` — the lock cover is up. The cover is opaque and the children are
 * still mounted behind it, so a capture taken now is a capture of the thing
 * the lock exists to hide.
 *
 * `leaving` — the app is no longer `active` and this phone can lock. This is
 * the recents snapshot, and it is the one with a caveat worth stating: the
 * snapshot is taken as the activity stops, and setting the flag on the way
 * out is a race against it. It wins on the devices this was tried on and it
 * is not guaranteed to. Keeping the flag on permanently is what would
 * guarantee it, and that is the behaviour being removed — so this is a
 * deliberate trade of a rare, brief exposure of the switcher thumbnail for
 * screenshots that work.
 *
 * Null on a phone with no screen lock in the `leaving` case, because there is
 * no lock to protect: blanking its switcher would cost the thumbnail and buy
 * nothing. A sensitive screen still blocks there — that opt-in is about the
 * content, not about the lock.
 */
export function captureBlock({
  canLockNow,
  covered,
  foreground,
  sensitive,
}: {
  /** Whether this phone has a credential the lock can use. */
  canLockNow: boolean;
  /** Whether the lock cover is currently over the app. */
  covered: boolean;
  /** Whether `AppState` says `active`. */
  foreground: boolean;
  /** Whether any mounted screen has asked for capture to be blocked. */
  sensitive: boolean;
}): CaptureBlock {
  // Order is the order of certainty. A screen that asked is the clearest
  // instruction in the list, and the lock being up is a fact rather than a
  // guess about what happens next.
  if (sensitive) return 'sensitive-screen';
  if (covered) return 'locked';
  if (!foreground && canLockNow) return 'leaving';
  return null;
}

/**
 * Make sense of whatever is in the keystore.
 *
 * Pure, so every shape can be tested without a device. Three builds have
 * written this record now and the older two carry fields that no longer mean
 * anything: an `enabled` flag from before the lock was mandatory, and a
 * `delay` from before the behaviour was fixed. Both are ignored rather than
 * migrated — there is nothing left for either to decide.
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
  /**
   * Whether the device unlock has already been passed this session.
   *
   * The only thing that decides between locked and open. `settings`,
   * `leftAt` and `now` were here too, for an interval comparison that no
   * longer exists.
   */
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

  // `unlocked` is the whole answer. There is no interval left to compare
  // against: the gate sets it false on a real departure and leaves it alone
  // for the app's own system screens, so the decision has already been made
  // by `locksOnReturn` before this runs.
  return input.unlocked ? 'open' : 'locked';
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
