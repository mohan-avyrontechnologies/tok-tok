/**
 * Watching the places a task is waiting at.
 *
 * ## The OS does the watching, not this app
 *
 * `Location.startGeofencingAsync` hands a list of circles to Android, which
 * notices crossings itself using radios it is already using for other things.
 * The alternative — `watchPositionAsync` and our own arithmetic — means waking
 * this app for every fix, all day, to answer a question the platform answers
 * for nearly nothing.
 *
 * That choice has a consequence worth stating: it retired code. Stage one of
 * this work built a presence state machine in `geofence.ts` with hysteresis,
 * a dwell timer, accuracy gating and thirty-odd tests, for exactly the job
 * this file does in four lines of registration. It was written before the API
 * had been read properly. Debouncing OS geofence events is not possible
 * anyway — an event carries the region, not a position, so there is nothing
 * to apply hysteresis *to*.
 *
 * ## What the phone decides and what the server decides
 *
 * The phone decides *that* a boundary was crossed; the server decides what
 * that means for which tasks. No coordinate is sent — the crossing names a
 * saved place, which the server already knows the position of, so place
 * reminders stay outside the consent that location history needs.
 *
 * ## The fences come from the server
 *
 * `GET /v1/obligations/fences` returns only places with a live
 * place-triggered task, and which edges matter at each. The phone could in
 * principle work that out from its own task lists, and would have to filter
 * on state, filter on trigger, group by place and then look each place up —
 * four chances to disagree with the server about which fences exist, on the
 * one decision where disagreeing means a reminder that silently never fires.
 */
import * as Location from 'expo-location';
import * as TaskManager from 'expo-task-manager';

import { api } from '../api';
import { currentGrant } from './capture';

/** The geofencing task. One for every fence; Android keys them by name. */
export const PLACE_FENCE_TASK = 'toktok.location.place-fences';

/**
 * Hand the current set of fences to the OS, or stop watching.
 *
 * Idempotent and safe to call often: it is called on launch, after a task is
 * confirmed, and when the app comes back to the foreground, because any of
 * those can be the moment the set changed.
 *
 * Returns how many fences are being watched, for the log and for tests.
 */
export async function syncFences(): Promise<number> {
  // Background permission, not foreground. A geofence that only fires while
  // the app is open is not a geofence — the whole point is the reminder that
  // arrives when somebody walks in with the phone in their pocket.
  if ((await currentGrant()) !== 'always') {
    await stopFences();
    return 0;
  }

  let regions: Location.LocationRegion[] = [];
  try {
    const { data, error } = await api.GET('/v1/obligations/fences', {});
    if (error || !data) return -1;
    regions = data.fences.map((fence) => ({
      identifier: fence.place_id,
      latitude: fence.latitude,
      longitude: fence.longitude,
      radius: fence.radius_m,
      // Both edges are registered whatever the tasks want, and the filtering
      // happens on the server. Asking Android for only one edge saves
      // nothing — it watches the boundary either way — and a fence
      // re-registered with different edges as tasks change is a fence that
      // can be wrong in one more way.
      notifyOnEnter: true,
      notifyOnExit: true,
    }));
  } catch {
    // Offline. Whatever was registered keeps running, which is the right
    // failure: a fence already with the OS does not need this app to work.
    return -1;
  }

  if (regions.length === 0) {
    await stopFences();
    return 0;
  }

  try {
    // Replaces the whole set rather than adding to it, which is what
    // `startGeofencingAsync` does when called again with the same task name.
    await Location.startGeofencingAsync(PLACE_FENCE_TASK, regions);
    // eslint-disable-next-line no-console
    console.log(`[fences] watching ${regions.length}`);
    return regions.length;
  } catch (error) {
    // eslint-disable-next-line no-console
    console.warn(`[fences] could not register: ${String(error)}`);
    return -1;
  }
}

export async function stopFences(): Promise<void> {
  try {
    if (await TaskManager.isTaskRegisteredAsync(PLACE_FENCE_TASK)) {
      await Location.stopGeofencingAsync(PLACE_FENCE_TASK);
      // eslint-disable-next-line no-console
      console.log('[fences] stopped');
    }
  } catch {
    // Nothing was running, or the module is unavailable. Either way there is
    // nothing watching and nothing to report.
  }
}

/**
 * Tell the server a boundary was crossed.
 *
 * Exported so the task definition stays a thin wrapper around it, and so the
 * interesting half is reachable without the module-scope import that defining
 * a task requires.
 *
 * Swallows its failures on purpose: this runs in a process Android woke for
 * a few seconds, there is nobody to tell, and the next crossing will try
 * again. A missed crossing costs one reminder; a crash in a background task
 * costs the OS's willingness to wake this app at all.
 */
export async function reportCrossing(
  placeId: string,
  crossing: 'arrive' | 'leave',
): Promise<void> {
  try {
    const { data, error } = await api.POST('/v1/obligations/crossings', {
      body: { place_id: placeId, crossing },
    });
    const started = data?.started?.length ?? 0;
    // eslint-disable-next-line no-console
    console.log(
      `[fences] ${crossing} at ${placeId}: ${error ? 'rejected' : `${started} task(s) started`}`,
    );
  } catch (error) {
    // eslint-disable-next-line no-console
    console.warn(`[fences] could not report ${crossing}: ${String(error)}`);
  }
}

/** Translate the platform's event type into the word the server uses. */
export function crossingFor(
  eventType: Location.LocationGeofencingEventType,
): 'arrive' | 'leave' | null {
  if (eventType === Location.LocationGeofencingEventType.Enter) return 'arrive';
  if (eventType === Location.LocationGeofencingEventType.Exit) return 'leave';
  // A third value this build has not heard of. Reported as nothing rather
  // than guessed at: firing on the wrong edge is a reminder to bring the
  // tiffin delivered on the way out of the house.
  return null;
}
