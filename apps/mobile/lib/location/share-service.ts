/**
 * Running a live share: the pure machine, the platform, and the server.
 *
 * `sharing.ts` decides, `capture.ts` asks the phone, the API stores. This is
 * the thin layer that holds the three together, and it owns exactly one piece
 * of judgement of its own — what to do when a fix arrives in a process that
 * was started by the operating system rather than by a person.
 *
 * ## Why the state is on disk
 *
 * The background task runs in a process this app did not start and may not
 * have been alive to set up. Android kills a backgrounded app and then wakes
 * it again to deliver a fix, with every module freshly imported and every
 * in-memory variable gone. So the share being published to cannot live in a
 * closure: it is written down when the share starts and read back by whatever
 * process happens to receive the next position.
 *
 * That is the same reasoning as `AlarmStore` in the alarm ringer, for the
 * same reason, and it is the part that people get wrong first — a live share
 * that works in the foreground and silently stops the moment the app is
 * backgrounded is the symptom.
 */
import * as SecureStore from 'expo-secure-store';

import { api } from '../api';
import { backgroundApi } from '../background-api';
import {
  cachedFix,
  currentFix,
  startLiveUpdates,
  stopLiveUpdates,
  type LiveWatchOptions,
} from './capture';
import { metresBetween, type Fix } from './position';
import {
  DEFAULT_PUBLISH,
  IDLE,
  durationMs,
  reduceShare,
  shouldPublish,
  type LiveDuration,
  type ShareEnd,
  type ShareState,
} from './sharing';

const KEY = 'location-share';

/**
 * What survives the process being killed.
 *
 * Deliberately only what the background task needs to do its job: which share
 * to publish to, when it ends, and the last position sent. Everything else is
 * re-derivable.
 */
interface StoredShare {
  shareId: string;
  conversationId: string;
  duration: LiveDuration;
  startedAtMs: number;
  expiresAtMs: number;
  lastLatitude: number | null;
  lastLongitude: number | null;
  lastAtMs: number | null;
}

async function readStored(): Promise<StoredShare | null> {
  try {
    const raw = await SecureStore.getItemAsync(KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StoredShare;
    return typeof parsed?.shareId === 'string' ? parsed : null;
  } catch {
    return null;
  }
}

async function writeStored(share: StoredShare | null): Promise<void> {
  try {
    if (share === null) await SecureStore.deleteItemAsync(KEY);
    else await SecureStore.setItemAsync(KEY, JSON.stringify(share));
  } catch {
    // A keychain that refused. The share still runs for this process; it
    // will not survive a restart, which is a degradation rather than a
    // failure and not worth interrupting somebody over.
  }
}

/** Rebuild the pure state from what was written down. */
export function stateFromStored(stored: StoredShare | null): ShareState {
  if (stored === null) return IDLE;
  return {
    status: 'sharing',
    shareId: stored.shareId,
    duration: stored.duration,
    startedAtMs: stored.startedAtMs,
    expiresAtMs: stored.expiresAtMs,
    lastPublished:
      stored.lastLatitude !== null && stored.lastLongitude !== null && stored.lastAtMs !== null
        ? {
            latitude: stored.lastLatitude,
            longitude: stored.lastLongitude,
            atMs: stored.lastAtMs,
          }
        : null,
  };
}

/** What is running right now, if anything. */
export async function currentShare(): Promise<ShareState> {
  const stored = await readStored();
  const state = stateFromStored(stored);
  // Checked on every read rather than only on a timer: a share whose instant
  // passed while nothing was running is over, and the first thing that looks
  // at it should say so.
  const { state: next, justEnded } = reduceShare(state, { type: 'tick', atMs: Date.now() });
  if (justEnded !== null) await finish(state, justEnded);
  return next;
}

export interface StartOptions {
  conversationId: string;
  duration: LiveDuration;
  notification: LiveWatchOptions;
}

/**
 * Begin sharing live.
 *
 * Order matters and is the opposite of the obvious one: the server is told
 * first, and only then does the phone start feeding it. A share that existed
 * on this device but not on the server would publish points that are
 * rejected; one that exists on the server and is not yet being fed simply
 * shows its first position, which is exactly what a pin looks like.
 */
export async function startLive(
  options: StartOptions,
): Promise<{ state: ShareState; why: string | null }> {
  // Stop anything already running. Two live shares at once is not a feature,
  // and the second would orphan the first on everybody else's map.
  const existing = await currentShare();
  if (existing.status === 'sharing') await stop('stopped');

  const attempt = await currentFix();
  const fix = attempt.ok ? attempt.value : await cachedFix();
  if (fix === null) return { state: IDLE, why: attempt.ok ? null : attempt.why };

  const { data, error } = await api.POST('/v1/location/shares', {
    body: {
      conversation_id: options.conversationId,
      kind: 'live',
      latitude: fix.latitude,
      longitude: fix.longitude,
      accuracy_m: Number.isFinite(fix.accuracyM) ? fix.accuracyM : undefined,
      minutes: minutesOf(options.duration),
    },
  });
  // The server's own words. This is the half that was invisible: a 422 here
  // reported as "could not start sharing" sent an entire investigation at
  // permissions and foreground services, when what the server actually said
  // was "That message has no file attached."
  if (error || !data) return { state: IDLE, why: serverSaid(error) };

  const startedAtMs = Date.now();
  await writeStored({
    shareId: data.id,
    conversationId: options.conversationId,
    duration: options.duration,
    startedAtMs,
    expiresAtMs: startedAtMs + durationMs(options.duration),
    lastLatitude: fix.latitude,
    lastLongitude: fix.longitude,
    lastAtMs: fix.atMs,
  });

  const started = await startLiveUpdates(options.notification);
  if (!started.ok) {
    // Permission withdrawn between the check and the call, or the platform
    // refused the service. Ending it rather than leaving a share that
    // publishes nothing — a marker frozen at one position for an hour is
    // worse than one that says it stopped.
    await stop('permission_lost');
    return { state: IDLE, why: started.why };
  }

  return { state: stateFromStored(await readStored()), why: null };
}

/**
 * Drop a single pin. No background work, no notification, nothing to stop.
 *
 * Returns the reason on failure rather than `false`, because there are three
 * of them — no fix, the platform refusing, the server refusing — and they
 * have three different fixes. Collapsing them into one boolean is what made
 * a server-side validation error read as "could not get a location".
 */
export async function sharePin(conversationId: string): Promise<{ why: string | null }> {
  const cached = await cachedFix();
  let fix = cached;
  let why: string | null = null;

  if (fix === null) {
    const attempt = await currentFix();
    if (attempt.ok) fix = attempt.value;
    else why = attempt.why;
  }
  if (fix === null) return { why: why ?? 'No position available right now.' };

  const { error } = await api.POST('/v1/location/shares', {
    body: {
      conversation_id: conversationId,
      kind: 'pin',
      latitude: fix.latitude,
      longitude: fix.longitude,
      accuracy_m: Number.isFinite(fix.accuracyM) ? fix.accuracyM : undefined,
    },
  });
  return { why: error ? serverSaid(error) : null };
}

/**
 * What the server said, if it said anything legible.
 *
 * The API returns `{code, message}` on a refusal and the message is written
 * for a person, so showing it is better than any sentence invented here —
 * and when it is missing, saying so is better than blaming the phone.
 */
function serverSaid(error: unknown): string {
  const body = error as { message?: unknown; code?: unknown } | null;
  if (typeof body?.message === 'string' && body.message.trim()) return body.message;
  if (typeof body?.code === 'string') return `The server refused this (${body.code}).`;
  return 'Could not reach the server. Check your connection and try again.';
}

/**
 * Hand a position to the server, if it is worth sending.
 *
 * Called from the background task, which means from a process that may have
 * just been created. Everything it needs comes off disk.
 */
export async function onFix(fix: Fix): Promise<void> {
  const stored = await readStored();
  if (stored === null) return;

  const state = stateFromStored(stored);
  const ticked = reduceShare(state, { type: 'tick', atMs: Date.now() });
  if (ticked.justEnded !== null) {
    await finish(state, ticked.justEnded);
    return;
  }

  const candidate = { latitude: fix.latitude, longitude: fix.longitude, atMs: fix.atMs };
  const last = state.status === 'sharing' ? state.lastPublished : null;
  const moved = last === null ? Number.POSITIVE_INFINITY : metresBetween(last, fix);

  if (!shouldPublish(state, candidate, moved, DEFAULT_PUBLISH)) return;

  // `backgroundApi`, because the fix that reaches here was usually delivered
  // by the OS to a process with no app in it — and the app's client waits for
  // a session gate that nothing in such a process will ever open. That is why
  // a live share went dead the moment the phone was pocketed: Android kept
  // delivering fixes and every upload waited at the gate until the process
  // was killed. It takes the in-memory token when there is one, so a fix
  // arriving while the app is open costs nothing extra.
  const { error } = await backgroundApi.POST('/v1/location/shares/{share_id}/points', {
    params: { path: { share_id: stored.shareId } },
    body: {
      latitude: fix.latitude,
      longitude: fix.longitude,
      accuracy_m: Number.isFinite(fix.accuracyM) ? fix.accuracyM : undefined,
      // The moment the fix was taken. A point that waited in a queue while
      // the phone was in a tunnel is four minutes old when it arrives, and a
      // track drawn in arrival order teleports.
      recorded_at: new Date(fix.atMs).toISOString(),
    },
  });

  if (error) {
    // The server refuses points for a share that is over, which is how a
    // phone that was offline through its own expiry finds out. Taking that
    // as the answer stops the queue rather than retrying it for ever.
    await finish(state, 'expired');
    return;
  }

  await writeStored({
    ...stored,
    lastLatitude: fix.latitude,
    lastLongitude: fix.longitude,
    lastAtMs: fix.atMs,
  });
}

/** Stop sharing, and tell the server why. */
export async function stop(reason: ShareEnd = 'stopped'): Promise<void> {
  const stored = await readStored();
  const state = stateFromStored(stored);
  await finish(state, reason);
}

/**
 * The one exit, so the three things that have to happen exactly once do.
 *
 * The platform stops feeding, the server hears, and the stored share goes —
 * in that order. Stopping the feed first means no fix can arrive for a share
 * that is being torn down, which is the race that otherwise resurrects it.
 */
async function finish(state: ShareState, reason: ShareEnd): Promise<void> {
  await stopLiveUpdates();

  if (state.status === 'sharing') {
    try {
      // Also reachable from the background: a share can run out while the
      // app is closed, and `onFix` is what notices.
      await backgroundApi.POST('/v1/location/shares/{share_id}/stop', {
        params: { path: { share_id: state.shareId } },
        // `expired` is the server's word, not a client's: it works that out
        // from the instant. A client reporting it would be telling the
        // server something it already knows better.
        body: { reason: reason === 'expired' ? 'stopped' : reason },
      });
    } catch {
      // Offline. The share still ends here and the server closes it on its
      // own clock — `is_live` is computed from the instant, so nobody sees a
      // live marker for a share that ran out.
    }
  }

  await writeStored(null);
}

function minutesOf(duration: LiveDuration): 15 | 60 | 480 {
  switch (duration) {
    case '15m':
      return 15;
    case '1h':
      return 60;
    case '8h':
      return 480;
  }
}
