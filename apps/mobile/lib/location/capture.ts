/**
 * Asking the phone where it is, and keeping it asking.
 *
 * The native half of the location feature. Everything that decides *what to
 * do* with a position lives next door in `geofence.ts`, `sharing.ts` and
 * `permissions.ts`, which are pure and tested; this is the part that cannot
 * be loaded under jest and so is kept as thin as it can be.
 *
 * ## The battery rules, which are the whole design
 *
 * A location feature that flattens a phone gets uninstalled before anybody
 * finds out whether it worked. So there are two modes and they are very
 * different:
 *
 * **Live sharing** asks for `Accuracy.Balanced` with a distance filter —
 * roughly a city block of movement before a new fix. That is tens of metres
 * of precision, which is what a map marker needs, and it lets the platform
 * use network and sensor positioning instead of waking the GPS chip.
 *
 * **Everything else** — geofencing and history — uses the lowest-power
 * source the platform will give. Android's own geofence API does the fence
 * work in the OS, not in this app, and costs almost nothing because the
 * radios are already being used for other things.
 *
 * What this never does is poll. `watchPositionAsync` with a distance filter
 * is an interrupt, not a loop: a phone sitting still produces no fixes and
 * costs nothing.
 *
 * ## The ongoing notification
 *
 * Android requires a visible, persistent notification for the whole time a
 * foreground service holds location, and `expo-location` builds one from the
 * `foregroundService` option. It is not decoration — it is the thing that
 * makes background collection honest, and Play reviews its presence.
 *
 * One limitation, recorded here rather than discovered later: expo-location's
 * notification takes a title, a body and a colour, and **cannot carry an
 * action button**. So the "one-tap off" is the notification itself, which
 * opens the app on the screen with the stop control. A true Stop action in
 * the shade needs the same kind of native module as `alarm-ringer`, and is
 * the next thing to build if tapping through proves to be one tap too many.
 */
import * as Location from 'expo-location';
import * as TaskManager from 'expo-task-manager';

import type { Fix } from './geofence';
import type { LocationGrant } from './permissions';

/** The background task that receives fixes while a live share runs. */
export const LIVE_SHARE_TASK = 'toktok.location.live-share';

/**
 * How far the phone must move before a new fix, in metres, while sharing.
 *
 * Matched to `DEFAULT_PUBLISH.minDistanceM` in `sharing.ts` on purpose: there
 * is no point waking for a fix the throttle would then discard. The two
 * numbers are the same decision expressed at two layers, and if one moves the
 * other should.
 */
export const LIVE_DISTANCE_FILTER_M = 50;

/** And how long before one regardless, so a stationary share stays alive. */
export const LIVE_INTERVAL_MS = 20_000;

/** Translate the platform's two answers into our one. */
export function toGrant(
  foreground: Location.PermissionStatus,
  background: Location.PermissionStatus | null,
): LocationGrant {
  if (foreground !== Location.PermissionStatus.GRANTED) {
    return foreground === Location.PermissionStatus.DENIED ? 'denied' : 'undetermined';
  }
  return background === Location.PermissionStatus.GRANTED ? 'always' : 'whenInUse';
}

/**
 * What is granted right now, asked without prompting.
 *
 * Safe to call on any screen. `getForegroundPermissionsAsync` reads; it is
 * `requestForegroundPermissionsAsync` that prompts, and that one is only
 * reachable through the consent machine — see `mayPrompt`.
 */
export async function currentGrant(): Promise<LocationGrant> {
  try {
    const foreground = await Location.getForegroundPermissionsAsync();
    if (foreground.status !== Location.PermissionStatus.GRANTED) {
      return toGrant(foreground.status, null);
    }
    const background = await Location.getBackgroundPermissionsAsync();
    return toGrant(foreground.status, background.status);
  } catch {
    // The module is unavailable — a build without it, or a platform that
    // has none. Reporting "undetermined" rather than "denied" keeps the
    // explanation screens reachable instead of showing a refusal nobody
    // made.
    return 'undetermined';
  }
}

/**
 * Whether location is switched on at the system level.
 *
 * A different question from permission and the one people actually hit.
 * Asked separately everywhere, because telling somebody to grant a
 * permission they already granted is the most confusing possible reply.
 */
export async function servicesEnabled(): Promise<boolean> {
  try {
    return await Location.hasServicesEnabledAsync();
  } catch {
    return false;
  }
}

/** Prompt for foreground access. Only legal from `mayPrompt() === 'foreground'`. */
export async function requestForeground(): Promise<LocationGrant> {
  const result = await Location.requestForegroundPermissionsAsync();
  return toGrant(result.status, null);
}

/**
 * Prompt for background access. Only legal from `mayPrompt() === 'background'`.
 *
 * On Android 11 and later this opens a settings page rather than a dialog, so
 * the app is backgrounded while it happens and may be killed. The caller must
 * re-read the grant when it returns rather than relying on this promise —
 * which is why the consent machine keeps `requestBackground` as a state that
 * survives a restart rather than a callback.
 */
export async function requestBackground(): Promise<LocationGrant> {
  const foreground = await Location.getForegroundPermissionsAsync();
  const result = await Location.requestBackgroundPermissionsAsync();
  return toGrant(foreground.status, result.status);
}

function toFix(location: Location.LocationObject): Fix {
  return {
    latitude: location.coords.latitude,
    longitude: location.coords.longitude,
    // The platform may omit accuracy. Reported as something unusable rather
    // than as zero, which would read as a perfect fix and let a geofence
    // fire on a guess — see `accuracyIsUsable`.
    accuracyM: location.coords.accuracy ?? Number.POSITIVE_INFINITY,
    atMs: location.timestamp,
  };
}

/**
 * One position, now.
 *
 * For dropping a pin, where the cost of a single GPS wake is worth paying
 * for a coordinate somebody is about to send to another person.
 */
export async function currentFix(): Promise<Fix | null> {
  try {
    const location = await Location.getCurrentPositionAsync({
      accuracy: Location.Accuracy.Balanced,
    });
    return toFix(location);
  } catch {
    // No fix available — indoors with services flaky, or a permission
    // revoked between the check and the call. The caller shows a message;
    // there is nothing to retry automatically.
    return null;
  }
}

/**
 * The last fix the platform already had, if it is recent enough to use.
 *
 * Free: no radio, no wake, no wait. Worth trying before `currentFix` for
 * anything that can tolerate a slightly stale position, which a pin dropped
 * from a stationary phone can.
 */
export async function cachedFix(maxAgeMs = 60_000): Promise<Fix | null> {
  try {
    const location = await Location.getLastKnownPositionAsync({ maxAge: maxAgeMs });
    return location ? toFix(location) : null;
  } catch {
    return null;
  }
}

export interface LiveWatchOptions {
  /** What the ongoing notification says while this runs. */
  notificationTitle: string;
  notificationBody: string;
}

/**
 * Start feeding fixes to the background task, with the notification Android
 * requires.
 *
 * Returns whether it started. False is a normal answer — permission can be
 * withdrawn between the check and the call — and the caller ends the share
 * rather than leaving one that publishes nothing.
 */
export async function startLiveUpdates(options: LiveWatchOptions): Promise<boolean> {
  try {
    const already = await TaskManager.isTaskRegisteredAsync(LIVE_SHARE_TASK);
    if (already) return true;

    await Location.startLocationUpdatesAsync(LIVE_SHARE_TASK, {
      // Balanced, not BestForNavigation. Tens of metres is what a map
      // marker needs, and the best accuracy setting wakes the GPS chip
      // continuously for precision nobody can see on a map at this zoom.
      accuracy: Location.Accuracy.Balanced,
      distanceInterval: LIVE_DISTANCE_FILTER_M,
      timeInterval: LIVE_INTERVAL_MS,
      // Lets the platform hold fixes briefly and hand them over together,
      // which is cheaper than waking this process for each one. The queue
      // is why points carry their own `recorded_at`.
      deferredUpdatesInterval: LIVE_INTERVAL_MS,
      pausesUpdatesAutomatically: false,
      foregroundService: {
        notificationTitle: options.notificationTitle,
        notificationBody: options.notificationBody,
        killServiceOnDestroy: true,
      },
    });
    return true;
  } catch {
    return false;
  }
}

/** Stop feeding fixes, and take the notification down with it. */
export async function stopLiveUpdates(): Promise<void> {
  try {
    if (await TaskManager.isTaskRegisteredAsync(LIVE_SHARE_TASK)) {
      await Location.stopLocationUpdatesAsync(LIVE_SHARE_TASK);
    }
  } catch {
    // Already stopped, or the task was never registered. Either way there is
    // nothing running and nothing to report.
  }
}

/** Whether the background task is currently feeding us. */
export async function liveUpdatesRunning(): Promise<boolean> {
  try {
    return await TaskManager.isTaskRegisteredAsync(LIVE_SHARE_TASK);
  } catch {
    return false;
  }
}

/** Turn a task payload into fixes, oldest first. */
export function fixesFromTask(data: unknown): Fix[] {
  const locations = (data as { locations?: Location.LocationObject[] } | undefined)?.locations;
  if (!Array.isArray(locations)) return [];
  return locations.map(toFix).sort((a, b) => a.atMs - b.atMs);
}
