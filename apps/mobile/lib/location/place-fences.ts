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
import { backgroundApi } from '../background-api';
import { currentGrant } from './capture';

/** The geofencing task. One for every fence; Android keys them by name. */
export const PLACE_FENCE_TASK = 'toktok.location.place-fences';

/**
 * The set last handed to the OS, as a string, for this process only.
 *
 * ## Why re-registering is not free
 *
 * Android delivers an **enter event immediately** when a fence is registered
 * around somewhere the phone already is. That is reasonable behaviour — the
 * answer to "am I inside this?" is yes — but it means every call to
 * `startGeofencingAsync` produces a fresh `arrive` for every fence you are
 * standing in. Seen on the device: two arrivals six seconds apart, one per
 * foreground sync.
 *
 * For a task set to fire on *arriving* that is not cosmetic. A crossing
 * starts the chase and resets its patience, so an "arrive at Home" task
 * would start nagging again every single time the app was opened at home.
 * Chase-until-done becomes chase-whenever-you-open-the-app.
 *
 * Per process on purpose, and that is what makes it safe. The two things
 * that drop fences — a reboot and a force-stop — also end the process, so a
 * new one starts with no memory and registers properly. There is no state
 * here that can outlive the thing it describes.
 */
let registered: string | null = null;

/**
 * When the fences were last handed to Android, as epoch milliseconds.
 *
 * Android answers "am I inside this?" the moment a fence is registered, by
 * delivering an enter event for every circle the phone is standing in. That
 * is reasonable of it and it is not an arrival — nobody went anywhere.
 *
 * The fingerprint above suppresses the *re-registration* case within one
 * process. This covers the cases it cannot: a fence set that genuinely
 * changed, which is what happens the moment somebody sets a new place
 * reminder while sitting at home, and a fresh process after a reboot or a
 * force-stop. Both hand Android a new list and both produce an immediate
 * enter.
 *
 * Zero means "not registered in this process", and an enter arriving then is
 * a real crossing — Android woke this process to deliver it.
 */
let registeredAt = 0;

/**
 * How long after registering an enter is still the platform answering a
 * question rather than reporting a journey.
 *
 * Android delivers the initial state within a second or two. Fifteen is
 * generous, and the direction of the error matters more than the number: a
 * real arrival inside the window is reported as initial, which costs one
 * delayed trigger — it fires on the next arrival instead. An initial state
 * mistaken for an arrival costs a reminder that goes off in somebody's
 * kitchen the moment they set it, which is the failure being fixed.
 */
const INITIAL_WINDOW_MS = 15_000;

/**
 * Whether an enter arriving now is Android reporting where the phone already
 * is, rather than a boundary being crossed.
 */
export function isInitialState(now: number = Date.now()): boolean {
  return registeredAt > 0 && now - registeredAt < INITIAL_WINDOW_MS;
}

/** The fences as a comparable string. Order-independent. */
function fingerprint(regions: Location.LocationRegion[]): string {
  return regions
    .map((r) => `${r.identifier}@${r.latitude},${r.longitude}/${r.radius}`)
    .sort()
    .join('|');
}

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
  const grant = await currentGrant();
  if (grant !== 'always') {
    // Said out loud, because this is the most common reason for a place
    // reminder never arriving and it is invisible from the app: "Allow all
    // the time" is a separate decision from "Allow while using the app", and
    // Android asks for it on its own screen.
    // eslint-disable-next-line no-console
    console.log(`[fences] not watching: background location is '${grant}', not 'always'`);
    await stopFences();
    return 0;
  }

  let regions: Location.LocationRegion[] = [];
  try {
    const { data, error } = await api.GET('/v1/obligations/fences', {});
    if (error || !data) {
      // eslint-disable-next-line no-console
      console.warn(`[fences] could not read the list: ${JSON.stringify(error)}`);
      return -1;
    }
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
  } catch (error) {
    // Offline. Whatever was registered keeps running, which is the right
    // failure: a fence already with the OS does not need this app to work.
    // eslint-disable-next-line no-console
    console.warn(`[fences] could not reach the server: ${String(error)}`);
    return -1;
  }

  if (regions.length === 0) {
    // Not an error: no live task has a place trigger. Logged all the same,
    // because "watching 0" and "could not find out" are different answers
    // and the difference is the whole of this feature.
    // eslint-disable-next-line no-console
    console.log('[fences] watching 0: no live task is waiting at a place');
    await stopFences();
    return 0;
  }

  // Unchanged, and already with the OS: leave it alone. Re-registering an
  // identical set would deliver another arrival for wherever the phone is
  // standing — see `registered`.
  //
  // The task registration is checked rather than assumed, because the set
  // being unchanged is not evidence that the OS still holds it: location can
  // be switched off and on again inside one process.
  const wanted = fingerprint(regions);
  if (wanted === registered && (await TaskManager.isTaskRegisteredAsync(PLACE_FENCE_TASK))) {
    return regions.length;
  }

  try {
    // Replaces the whole set rather than adding to it, which is what
    // `startGeofencingAsync` does when called again with the same task name.
    await Location.startGeofencingAsync(PLACE_FENCE_TASK, regions);
    // Stamped after the call, so the window starts when Android actually has
    // the fences rather than when this function was entered.
    registeredAt = Date.now();
    registered = wanted;
    // The ids as well as the count. A count answers "is anything watched";
    // the ids answer "is the thing I am standing in one of them", which is
    // the question somebody debugging a reminder that did not arrive is
    // actually asking. No coordinates: a log line is the wrong place for
    // where somebody lives, and the id is enough to join against the
    // server's own list.
    // eslint-disable-next-line no-console
    console.log(
      `[fences] watching ${regions.length}: ${regions.map((r) => r.identifier).join(', ')}`,
    );
    return regions.length;
  } catch (error) {
    registered = null;
    // eslint-disable-next-line no-console
    console.warn(`[fences] could not register: ${String(error)}`);
    return -1;
  }
}

export async function stopFences(): Promise<void> {
  registered = null;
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
 *
 * ## `backgroundApi`, and this was the bug
 *
 * The app's client waits at the session gate for `AuthProvider` to settle.
 * There is no provider in the process Android wakes for a crossing, so
 * nothing ever opened that gate and this function waited there until the OS
 * killed it. No request was made and nothing was logged — the log line is
 * after the await.
 *
 * So place reminders could not fire when the app was closed, which is the
 * only case they exist for, and the symptom was indistinguishable from the
 * geofence never being registered at all. See `lib/background-api.ts`.
 */
export async function reportCrossing(
  placeId: string,
  crossing: 'arrive' | 'leave',
  options: { initial?: boolean } = {},
): Promise<void> {
  try {
    const { data, error } = await backgroundApi.POST('/v1/obligations/crossings', {
      body: {
        place_id: placeId,
        crossing,
        // Reported rather than suppressed here.
        //
        // Dropping it on the device would lose the one useful thing it
        // says: the phone is inside this place *now*. The server uses that
        // to require a departure before the next arrival counts, which is
        // what stops a reminder set at home from firing in the kitchen —
        // and it survives a reboot, where this process has no memory at all.
        initial: options.initial ?? false,
      },
    });
    const started = data?.started?.length ?? 0;
    // eslint-disable-next-line no-console
    console.log(
      `[fences] ${crossing}${options.initial ? ' (initial state)' : ''} at ${placeId}: ` +
        `${error ? 'rejected' : `${started} task(s) started`}`,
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
