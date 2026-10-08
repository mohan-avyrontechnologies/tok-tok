/**
 * An invite code that arrived before we knew who was holding the phone.
 *
 * `toktok://join/<code>` can be tapped at any moment, including by somebody who
 * has never signed in — an invite link is the one deep link whose *whole point*
 * is to reach people who may not have an account yet. The root navigator sends
 * anybody anonymous to sign-in, which would throw the code away, so it is kept
 * here across that redirect and picked up once the session resolves.
 *
 * This is the same shape as the share-intent handling in `app/_layout.tsx`,
 * which solves the identical problem for a recording shared in from the dialer:
 * hold the thing the app was opened *for*, let the auth redirect happen, then
 * act on it when `status` finally turns authenticated.
 *
 * Module state rather than a React context: it has to survive being read from
 * inside a navigation effect, it is written before any provider has mounted, and
 * there is exactly one phone and one person. A context would add a provider and
 * a re-render for a single nullable string.
 *
 * Not persisted to disk, deliberately. A code that outlives the app's process
 * would mean somebody who dismissed an invite yesterday gets dragged into that
 * group when they next open the app for an unrelated reason.
 */

let pending: string | null = null;

/**
 * Pull a join code out of a deep link, or return null.
 *
 * Parsed from the raw string rather than with `Linking.parse`, which splits a
 * custom scheme inconsistently: in `toktok://join/ABC` the `join` lands in
 * `hostname` and `ABC` in `path`, while in `https://host/join/ABC` the whole
 * `join/ABC` is the path. Reading the segments directly is the same code for
 * both and can be tested without a native module.
 */
export function joinCodeFrom(url: string | null | undefined): string | null {
  if (!url) return null;

  // Drop the scheme, then any query or fragment — a code never contains either,
  // and `token_urlsafe` output would be corrupted by keeping them.
  const withoutScheme = url.replace(/^[a-zA-Z][a-zA-Z0-9+.-]*:\/{0,3}/, '');
  const path = withoutScheme.split(/[?#]/)[0] ?? '';

  const segments = path.split('/').filter(Boolean);
  const at = segments.indexOf('join');
  if (at === -1) return null;

  const code = segments[at + 1];
  if (!code) return null;

  // `secrets.token_urlsafe` yields base64url, so anything outside that alphabet
  // did not come from this server and is not worth sending to it.
  return /^[A-Za-z0-9_-]+$/.test(code) ? decodeURIComponent(code) : null;
}

/** Hold a code until somebody is signed in to use it. */
export function remember(code: string): void {
  pending = code;
}

/**
 * Read and clear.
 *
 * Clearing on read is what stops the navigator looping: the effect that consumes
 * this runs again on every `status` change, and a code that stayed put would
 * send the person back to the join screen each time.
 */
export function take(): string | null {
  const code = pending;
  pending = null;
  return code;
}

/** Whether a code is waiting, without consuming it. */
export function isWaiting(): boolean {
  return pending !== null;
}

/**
 * Discard a held code.
 *
 * Exported for the tests, which is an honest reason: this module's state is a
 * module-level binding, so there is no other way for one case to start from a
 * known-empty holder. No screen calls it — `take` is what consumes a code in
 * normal use.
 */
export function clear(): void {
  pending = null;
}
