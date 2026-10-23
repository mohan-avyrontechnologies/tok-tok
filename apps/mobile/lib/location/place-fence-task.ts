/**
 * The task Android calls when a place boundary is crossed.
 *
 * Imported for its side effect — defining the task — and that import has to
 * happen at module scope, before React renders anything. When Android
 * notices a crossing it creates this process, loads the JavaScript bundle,
 * and looks for a task with this name. If the file that defines it is only
 * reached through a screen, the task does not exist yet and the crossing is
 * dropped.
 *
 * The symptom is the one every geofencing feature has first: it works
 * perfectly while the app is open and silently never fires when it is closed,
 * which is the only case that matters. So this is imported from
 * `app/_layout.tsx`, the earliest thing that always runs — beside
 * `live-share-task.ts`, which exists for the same reason.
 */
import * as Location from 'expo-location';
import * as TaskManager from 'expo-task-manager';

import { crossingFor, isInitialState, reportCrossing, PLACE_FENCE_TASK } from './place-fences';

TaskManager.defineTask(PLACE_FENCE_TASK, async ({ data, error }) => {
  if (error) {
    // The platform reporting a problem with the fence rather than a crossing.
    // Nothing useful to do from here: the fences are re-registered on the
    // next foreground, which is the only repair available.
    // eslint-disable-next-line no-console
    console.warn(`[fences] task error: ${error.message}`);
    return;
  }

  const payload = data as
    | { eventType?: Location.LocationGeofencingEventType; region?: { identifier?: string } }
    | undefined;

  // Logged before anything can fail, and that is deliberate.
  //
  // Every other line in this file used to come after an await that never
  // returned — the crossing report waited on a session gate nothing in this
  // process opens — so a geofence that fired perfectly produced no evidence
  // whatsoever. "Android is not firing" and "the report hung" looked
  // identical from a logcat, and two days went into the wrong one of them.
  // This line separates them for ever.
  // eslint-disable-next-line no-console
  console.log(
    `[fences] woken: event=${String(payload?.eventType)} region=${String(payload?.region?.identifier)}`,
  );

  const crossing = payload?.eventType === undefined ? null : crossingFor(payload.eventType);
  // The identifier is the saved place's id, set when the fence was
  // registered. It is the whole payload we need — no coordinate is read here
  // and none is sent.
  const placeId = payload?.region?.identifier;

  if (!crossing || !placeId) {
    // eslint-disable-next-line no-console
    console.warn('[fences] crossing with no edge or no place; ignoring');
    return;
  }

  // An enter arriving on the heels of registration is Android telling us
  // where the phone already is. Reported as such rather than as an arrival:
  // see `isInitialState`.
  const initial = crossing === 'arrive' && isInitialState();
  await reportCrossing(placeId, crossing, { initial });
});
