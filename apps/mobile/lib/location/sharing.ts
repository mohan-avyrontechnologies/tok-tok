/**
 * Sharing where you are, and stopping.
 *
 * Pure. The state machine for a location share — a pin, which is one
 * coordinate and done, or a live share, which keeps publishing until it
 * expires or somebody stops it.
 *
 * ## The two failures worth designing against
 *
 * **A live share that outlives its welcome.** Somebody shares for fifteen
 * minutes, the app is killed, and the phone keeps publishing because nothing
 * was counting. So nothing counts down: the expiry is an instant, written at
 * the start, and every decision compares against it. A share whose end has
 * passed is over whether or not this process was alive to see it happen —
 * the same reasoning `app-lock.ts` uses for the grace period, and for the
 * same reason, which is that Android kills backgrounded apps constantly.
 *
 * **A live share that flattens the battery.** A location fix every second
 * for eight hours is a dead phone by lunchtime and tells the recipient
 * nothing a fix every twenty seconds would not. `shouldPublish` is the
 * throttle, and it is deliberately two rules rather than one: time alone
 * republishes a stationary phone forever, and distance alone goes silent
 * when somebody stops moving, which reads as the share having broken.
 */

/** What kind of share this is. */
export type ShareKind = 'pin' | 'live';

/** How long a live share may run. */
export type LiveDuration = '15m' | '1h' | '8h';

export const LIVE_DURATIONS: readonly LiveDuration[] = ['15m', '1h', '8h'];

const DURATION_MS: Record<LiveDuration, number> = {
  '15m': 15 * 60_000,
  '1h': 60 * 60_000,
  '8h': 8 * 60 * 60_000,
};

export function durationMs(duration: LiveDuration): number {
  return DURATION_MS[duration];
}

export function durationLabel(duration: LiveDuration): string {
  switch (duration) {
    case '15m':
      return '15 minutes';
    case '1h':
      return '1 hour';
    case '8h':
      return '8 hours';
  }
}

/**
 * Why a live share ended.
 *
 * Four, and they are not interchangeable: the recipient's map should say
 * "sharing ended" for a deliberate stop and "sharing ended at 4:05" for an
 * expiry, and a share that ended because permission was withdrawn is the
 * only one the person who started it needs telling about.
 */
export type ShareEnd = 'stopped' | 'expired' | 'permission_lost' | 'signed_out';

export type ShareState =
  | { status: 'idle' }
  | {
      status: 'sharing';
      shareId: string;
      duration: LiveDuration;
      startedAtMs: number;
      /** The instant it ends. Not a countdown — see the note above. */
      expiresAtMs: number;
      /** The last position actually published, for the throttle. */
      lastPublished: PublishedPoint | null;
    }
  | { status: 'ended'; shareId: string; reason: ShareEnd; endedAtMs: number };

export interface PublishedPoint {
  latitude: number;
  longitude: number;
  atMs: number;
}

export const IDLE: ShareState = { status: 'idle' };

export type ShareEvent =
  | { type: 'start'; shareId: string; duration: LiveDuration; atMs: number }
  | { type: 'stop'; atMs: number }
  | { type: 'permission_lost'; atMs: number }
  | { type: 'signed_out'; atMs: number }
  /** A clock tick, or any moment the caller wants expiry re-checked. */
  | { type: 'tick'; atMs: number }
  | { type: 'published'; point: PublishedPoint };

export interface ShareTransition {
  state: ShareState;
  /** True on the transition into `ended`, so the caller tells the server once. */
  justEnded: ShareEnd | null;
}

export function reduceShare(state: ShareState, event: ShareEvent): ShareTransition {
  switch (event.type) {
    case 'start':
      // Starting replaces whatever came before. Two live shares at once is
      // not a feature anybody asked for, and the second would quietly
      // orphan the first.
      return {
        state: {
          status: 'sharing',
          shareId: event.shareId,
          duration: event.duration,
          startedAtMs: event.atMs,
          expiresAtMs: event.atMs + durationMs(event.duration),
          lastPublished: null,
        },
        justEnded: null,
      };

    case 'stop':
      return end(state, 'stopped', event.atMs);

    case 'permission_lost':
      return end(state, 'permission_lost', event.atMs);

    case 'signed_out':
      return end(state, 'signed_out', event.atMs);

    case 'tick':
      if (state.status !== 'sharing') return { state, justEnded: null };
      // `>=` so a share is over at its expiry instant rather than one tick
      // later. The boundary belongs to the end: "15 minutes" that keeps
      // publishing at 15:00.001 is a promise broken by a rounding choice.
      return event.atMs >= state.expiresAtMs
        ? end(state, 'expired', state.expiresAtMs)
        : { state, justEnded: null };

    case 'published':
      if (state.status !== 'sharing') return { state, justEnded: null };
      return { state: { ...state, lastPublished: event.point }, justEnded: null };
  }
}

function end(state: ShareState, reason: ShareEnd, atMs: number): ShareTransition {
  // Ending something already ended is not an event. The stop button and an
  // expiry tick can land in either order, and only one of them should tell
  // the server.
  if (state.status !== 'sharing') return { state, justEnded: null };
  return {
    state: { status: 'ended', shareId: state.shareId, reason, endedAtMs: atMs },
    justEnded: reason,
  };
}

/** How much time is left, in milliseconds. Zero once it is over. */
export function remainingMs(state: ShareState, nowMs: number): number {
  if (state.status !== 'sharing') return 0;
  return Math.max(0, state.expiresAtMs - nowMs);
}

export interface PublishPolicy {
  /** Never publish more often than this. */
  minIntervalMs: number;
  /** Publish regardless once this long has passed, even standing still. */
  maxIntervalMs: number;
  /** Publish once the phone has moved this far since the last one. */
  minDistanceM: number;
}

/**
 * The throttle, and the reason there are three numbers in it.
 *
 * `minInterval` is the floor — the platform will happily deliver fixes faster
 * than anybody needs them. `minDistance` is what makes movement interesting.
 * `maxInterval` is what keeps a stationary share alive on the recipient's
 * screen, because a map that has not updated in ten minutes is
 * indistinguishable from a share that has broken.
 */
export const DEFAULT_PUBLISH: PublishPolicy = {
  minIntervalMs: 10_000,
  maxIntervalMs: 2 * 60_000,
  minDistanceM: 50,
};

/**
 * Whether this fix is worth sending.
 *
 * Takes the distance rather than computing it, so this module needs no
 * geometry and the caller can use whichever measure it already has — see
 * `metresBetween` in `geofence.ts`.
 */
export function shouldPublish(
  state: ShareState,
  candidate: PublishedPoint,
  movedM: number,
  policy: PublishPolicy = DEFAULT_PUBLISH,
): boolean {
  if (state.status !== 'sharing') return false;

  const last = state.lastPublished;
  // The first fix of a share always goes. A live share whose map is empty
  // for the first two minutes looks broken on the other end.
  if (last === null) return true;

  const since = candidate.atMs - last.atMs;
  // A fix older than the one already sent is out-of-order delivery, which
  // happens when a queued fix arrives late. Dropping it keeps the track from
  // jumping backwards.
  if (since <= 0) return false;
  if (since < policy.minIntervalMs) return false;
  if (since >= policy.maxIntervalMs) return true;

  return movedM >= policy.minDistanceM;
}
