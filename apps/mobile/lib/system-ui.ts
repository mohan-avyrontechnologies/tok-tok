/**
 * Marking the moments when Tok-Tok itself sends the person to a system screen.
 *
 * ## The bug this exists for
 *
 * The app lock engages when the app stops being `active`, which is the only
 * signal Android offers — and it is the same signal for two completely
 * different events. Somebody pressing Home has left Tok-Tok. Somebody tapping
 * the microphone button has *not*: the app put a permission prompt in front of
 * them, and that prompt is Android's window rather than ours.
 *
 * Treating the second as the first locked the app on every permission prompt,
 * file picker, camera launch and share sheet. With "lock immediately" that
 * meant recording and uploading a document were not merely awkward but
 * impossible — the lock landed between the tap and the result, every time.
 *
 * ## Why a counter and not a boolean
 *
 * These nest and overlap. Attaching a document asks for a permission and then
 * opens a picker; a recording asks for the microphone while a share sheet from
 * a previous action may still be settling. A boolean set by the second and
 * cleared by the first would leave the window open, which is worse than
 * leaving it shut: an open window means the lock never engages at all.
 *
 * ## Why there is a tail
 *
 * The ordering between a promise resolving and `AppState` reporting `active`
 * is not guaranteed, and on Android it is routinely the wrong way round — the
 * app is told it is active again a beat *after* `requestPermissionsAsync`
 * returns. Clearing the flag the instant the promise settles would therefore
 * clear it just before the event that needs to read it.
 *
 * So leaving is recorded rather than erased, and the flag stays true for a
 * short tail afterwards. The tail is the thing that makes this work in
 * practice, and it is why `expectingSystemUi` takes the current instant.
 */

/** How many system launches are in flight right now. */
let active = 0;

/** When the last one finished, for the tail. Null when none has. */
let endedAt: number | null = null;

/**
 * How long after a system launch finishes to keep believing it.
 *
 * Short, because this window is one in which the lock does not engage, and a
 * long one would be a hole somebody could walk out of the app through. Two
 * seconds covers the `AppState` round trip with room to spare.
 */
export const TAIL_MS = 2_000;

/**
 * Run something that will put a system screen in front of the person.
 *
 * Wrap the *launch*, not the handling of its result:
 *
 *     const granted = await aroundSystemUi(() =>
 *       Audio.requestPermissionsAsync(),
 *     );
 *
 * Always use this rather than the two functions below. The `finally` is the
 * whole point — a launch that throws must still release the flag, and a
 * forgotten release is a lock that never engages again until the app restarts.
 */
export async function aroundSystemUi<T>(
  launch: () => Promise<T>,
  /**
   * What this launch is, for the log.
   *
   * Optional, and worth passing. The first round of this fix wrapped the
   * camera *launch* and missed the camera *permission*, so the camera still
   * locked the app on its first use — and finding that out took a report, a
   * grep and a guess. A labelled launch says so in the log instead.
   */
  label = 'system-ui',
): Promise<T> {
  enterSystemUi();
  // eslint-disable-next-line no-console
  console.log(`[system-ui] → ${label}`);
  try {
    return await launch();
  } finally {
    leaveSystemUi();
    // eslint-disable-next-line no-console
    console.log(`[system-ui] ← ${label}`);
  }
}

/**
 * Mark a system launch as started.
 *
 * Exported for the one case `aroundSystemUi` cannot express: a launch whose
 * end is reported somewhere other than where it began, like a share sheet
 * dismissed by a callback. Prefer the wrapper everywhere else.
 */
export function enterSystemUi(): void {
  active += 1;
}

export function leaveSystemUi(now: number = Date.now()): void {
  // Floored at zero. An unbalanced release — a double `finally`, a callback
  // that fires twice — must not drive the count negative, because a negative
  // count would make the next genuine launch look like no launch at all.
  active = Math.max(0, active - 1);
  if (active === 0) endedAt = now;
}

/**
 * Whether the app is in, or has just come out of, one of its own system
 * screens.
 *
 * Takes the instant so it is testable and so the caller's clock is the one
 * that decides.
 */
export function expectingSystemUi(now: number = Date.now()): boolean {
  if (active > 0) return true;
  if (endedAt === null) return false;
  const since = now - endedAt;
  // A clock that went backwards reads as "not recent". The safe direction
  // here is to lock: a stale flag that says "this was us" is a lock that
  // does not engage.
  if (since < 0) return false;
  return since < TAIL_MS;
}

/** For tests, and for a sign-out that resets the device. */
export function resetSystemUi(): void {
  active = 0;
  endedAt = null;
}
