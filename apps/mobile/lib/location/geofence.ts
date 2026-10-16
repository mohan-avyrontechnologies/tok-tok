/**
 * Deciding that somebody has arrived somewhere, or left it.
 *
 * ## Most of this is not used, and that is worth knowing before reading it
 *
 * `Fix`, `Coordinates` and `metresBetween` are used — by `capture.ts` and by
 * the live-share throttle. The presence machine below them is not:
 * `presenceFor`, `advance`, `INITIAL_STATE`, `GeofenceState`,
 * `GeofenceResult`, `GeofenceOptions`, `DEFAULT_OPTIONS` and
 * `accuracyIsUsable` have no callers.
 *
 * They were written before the platform API had been read properly. Place
 * triggers are handed to `Location.startGeofencingAsync`, which gives the
 * circles to Android and lets the OS notice crossings using radios it is
 * already using — nearly free, and it works with the app killed, which is the
 * only case a place reminder is for. Watching positions ourselves to run the
 * machine below would mean waking this app for every fix all day to answer a
 * question the platform answers for nothing.
 *
 * The machine also cannot be layered on top of OS geofencing even as a
 * filter, which is the thing I expected to be able to do: a geofence event
 * carries the region that was crossed and *not* a position, so there is
 * nothing for hysteresis or accuracy gating to be applied to.
 *
 * Left in place rather than deleted, as a decision for somebody rather than
 * one taken quietly in a feature commit — it is two hundred lines and thirty
 * tests, and if Android's geofencing turns out too noisy on the phones this
 * ships to, this is what would replace it. Everything below the next heading
 * describes that unused design, and the reasoning in it is still correct
 * about the problem; it is only wrong about who solves it.
 *
 * ## The reasoning, which still holds
 *
 * Pure — no native import, no clock, no storage. The platform tells us where
 * the phone is; everything about what that *means* is here, because it is the
 * part that can be got wrong in ways nobody notices until a reminder fires in
 * a car park at sixty miles an hour.
 *
 * ## Why this is not "is the distance less than the radius"
 *
 * That version of this feature fires while somebody drives past their office
 * on the way somewhere else, fires again every time the GPS fix jitters
 * across the boundary, and fires the moment you create the reminder while
 * sitting at the place it names. All three are the same bug — a position is
 * not a presence — and all three are what the four rules below exist for.
 *
 * **Accuracy gating.** A fix accurate to five hundred metres says nothing
 * about a hundred-metre radius. Treated as `unknown` rather than as inside or
 * outside, because the alternative is a reminder fired on a guess.
 *
 * **Hysteresis.** Leaving uses a wider radius than arriving. A phone sitting
 * still at the edge of a circle produces fixes on both sides of it for as
 * long as it sits there, and without this that is an arrive/leave pair every
 * few seconds, each one a notification.
 *
 * **Dwell.** Arriving requires staying. Driving past a place is
 * indistinguishable from reaching it on a single fix, and the difference is
 * whether you are still there a minute later.
 *
 * **No transition from `unknown`.** Creating "remind me when I reach the
 * office" while at the office must not fire immediately, and neither must the
 * first fix after a reboot. A trigger needs a *change*, and the first thing
 * this ever learns about a place is a state, not a change.
 */

export type PlaceKind = 'home' | 'office' | 'custom';

/** When to fire, relative to a place. */
export type GeofenceTrigger = 'arrive' | 'leave';

export interface Coordinates {
  latitude: number;
  longitude: number;
}

export interface Fix extends Coordinates {
  /**
   * The platform's own estimate, in metres, of how wrong this might be.
   *
   * Not optional, because a fix that cannot say is a fix that cannot be
   * trusted against a radius — see `accuracyIsUsable`.
   */
  accuracyM: number;
  /** When the fix was taken, not when it was processed. */
  atMs: number;
}

export interface Place {
  id: string;
  label: string;
  kind: PlaceKind;
  latitude: number;
  longitude: number;
  /** How close counts as being here. */
  radiusM: number;
}

/**
 * The smallest radius a place may have.
 *
 * Consumer GPS is good to roughly ten metres in the open and far worse
 * between buildings, so a fifty-metre circle is already optimistic. Anything
 * tighter does not describe a place, it describes a spot the phone will
 * wander in and out of while sitting on a desk.
 */
export const MIN_RADIUS_M = 50;

/**
 * The largest.
 *
 * Past this it stops being "at the office" and becomes "in the city", which
 * is a reminder that fires on the wrong side of a commute.
 */
export const MAX_RADIUS_M = 2_000;

export const DEFAULT_RADIUS_M = 150;

/** Where the phone is, as far as one place is concerned. */
export type Presence = 'inside' | 'outside' | 'unknown';

export interface GeofenceOptions {
  /**
   * How much wider the circle is on the way out, as a multiplier.
   *
   * 1.25 means a hundred-metre place is left at a hundred and twenty-five.
   * The gap is the hysteresis: a phone sitting still at the boundary stays in
   * whichever state it was in rather than oscillating.
   */
  exitFactor: number;
  /**
   * How long inside before an arrival counts, in milliseconds.
   *
   * The difference between reaching a place and driving past it. Two minutes
   * is long enough to exclude a road that runs through the circle and short
   * enough that somebody walking in from the car park is not still waiting.
   */
  dwellMs: number;
  /**
   * How long after firing before the same trigger may fire again.
   *
   * Protects against the one case hysteresis does not: a genuine walk in and
   * out — to a car, to lunch — which is two real crossings and one reminder
   * anybody wants.
   */
  cooldownMs: number;
  /**
   * The worst accuracy still worth believing, as a multiple of the radius.
   *
   * At 1.0 a fix must be at least as precise as the circle is wide. Larger
   * values accept vaguer fixes and fire on less evidence.
   */
  accuracyFactor: number;
}

export const DEFAULT_OPTIONS: GeofenceOptions = {
  exitFactor: 1.25,
  dwellMs: 2 * 60_000,
  cooldownMs: 10 * 60_000,
  accuracyFactor: 1.0,
};

/**
 * Great-circle distance in metres.
 *
 * Haversine rather than a planar approximation. The error from treating
 * degrees as flat is small at these distances and grows with latitude, and
 * "small" is not a word that belongs near a fifty-metre circle.
 */
export function metresBetween(a: Coordinates, b: Coordinates): number {
  const R = 6_371_000;
  const toRad = (deg: number) => (deg * Math.PI) / 180;

  const dLat = toRad(b.latitude - a.latitude);
  const dLon = toRad(b.longitude - a.longitude);
  const lat1 = toRad(a.latitude);
  const lat2 = toRad(b.latitude);

  const h =
    Math.sin(dLat / 2) ** 2 + Math.cos(lat1) * Math.cos(lat2) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
}

/** Whether a fix is precise enough to say anything about this place. */
export function accuracyIsUsable(
  fix: Fix,
  place: Place,
  options: GeofenceOptions = DEFAULT_OPTIONS,
): boolean {
  // A non-finite or negative accuracy is the platform saying it does not
  // know. Treated as unusable rather than as perfect.
  if (!Number.isFinite(fix.accuracyM) || fix.accuracyM < 0) return false;
  return fix.accuracyM <= place.radiusM * options.accuracyFactor;
}

/**
 * Where this fix puts the phone, given where it was.
 *
 * `previous` matters because of hysteresis: the boundary is in a different
 * place depending on which side you are coming from.
 */
export function presenceFor(
  place: Place,
  fix: Fix,
  previous: Presence,
  options: GeofenceOptions = DEFAULT_OPTIONS,
): Presence {
  if (!accuracyIsUsable(fix, place, options)) return 'unknown';

  const distance = metresBetween(place, fix);
  // Coming from inside, the circle is wider. Coming from outside or from
  // nothing, it is the radius as written.
  const edge = previous === 'inside' ? place.radiusM * options.exitFactor : place.radiusM;
  return distance <= edge ? 'inside' : 'outside';
}

/**
 * What this fence knows between fixes.
 *
 * Carried by the caller rather than held here, so the whole module stays
 * pure and the state can be persisted across a process the system killed —
 * which, for something that runs in the background for days, it will.
 */
export interface GeofenceState {
  presence: Presence;
  /** When the phone first appeared inside, for the dwell rule. Null outside. */
  insideSinceMs: number | null;
  /** When each trigger last fired, for the cooldown rule. */
  lastFiredAtMs: Partial<Record<GeofenceTrigger, number>>;
  /**
   * Whether this visit has lasted long enough to count as being here.
   *
   * The difference between reaching a place and driving through it, and it
   * gates *both* triggers — you cannot leave somewhere you were never at, so
   * a car passing through the circle produces neither an arrival nor a
   * departure.
   */
  establishedInside: boolean;
  /**
   * Whether this visit began by crossing in from outside.
   *
   * False when the first fix of all put the phone inside, which is what
   * happens when somebody creates "remind me when I reach the office" while
   * sitting at the office. That is not an arrival and must not fire one —
   * but it *is* a presence, so leaving later fires normally. Tracking how
   * the visit began is the only way to tell those two apart, because by the
   * time the dwell completes the presence looks identical either way.
   */
  arrivedFromOutside: boolean;
}

export const INITIAL_STATE: GeofenceState = {
  presence: 'unknown',
  insideSinceMs: null,
  lastFiredAtMs: {},
  establishedInside: false,
  arrivedFromOutside: false,
};

export interface GeofenceResult {
  state: GeofenceState;
  /** The trigger that just became true, or null. */
  fired: GeofenceTrigger | null;
}

/**
 * Advance one fence by one fix.
 *
 * Returns the trigger that fired, if any, and the state to keep. Pure: the
 * caller decides what firing means.
 */
export function advance(
  place: Place,
  fix: Fix,
  state: GeofenceState,
  options: GeofenceOptions = DEFAULT_OPTIONS,
): GeofenceResult {
  const presence = presenceFor(place, fix, state.presence, options);

  // An unusable fix teaches nothing. Deliberately does not reset the dwell
  // clock: a person sitting indoors at their office produces plenty of vague
  // fixes, and treating each as "left" would mean the dwell never completes.
  if (presence === 'unknown') {
    return { state: { ...state, presence: state.presence }, fired: null };
  }

  if (presence === 'inside') {
    const continuing = state.presence === 'inside';
    const insideSinceMs = continuing ? state.insideSinceMs : fix.atMs;
    // How this visit started, remembered for as long as it lasts. A visit
    // that began from `unknown` never becomes an arrival however long it
    // runs.
    const arrivedFromOutside = continuing
      ? state.arrivedFromOutside
      : state.presence === 'outside';

    const dwelled = insideSinceMs !== null && fix.atMs - insideSinceMs >= options.dwellMs;
    const established = state.establishedInside || dwelled;

    // Fires on the fix that completes the dwell, once per visit, and only
    // for a visit that began by crossing in.
    const becomingEstablished = established && !state.establishedInside;
    if (
      becomingEstablished &&
      arrivedFromOutside &&
      allowed('arrive', state, fix.atMs, options)
    ) {
      return {
        state: {
          presence: 'inside',
          insideSinceMs,
          lastFiredAtMs: { ...state.lastFiredAtMs, arrive: fix.atMs },
          establishedInside: true,
          arrivedFromOutside,
        },
        fired: 'arrive',
      };
    }

    return {
      state: {
        presence: 'inside',
        insideSinceMs,
        lastFiredAtMs: state.lastFiredAtMs,
        establishedInside: established,
        arrivedFromOutside,
      },
      fired: null,
    };
  }

  // Outside. Leaving needs no dwell of its own — the hysteresis gap has
  // already done that job, because crossing the wider circle takes real
  // movement — but it does need the visit to have been real. Driving through
  // the circle is not a departure, and `establishedInside` is what says so.
  //
  // It deliberately does *not* require `arrivedFromOutside`: "remind me when
  // I leave the office", set while at the office, should fire when you leave.
  const wasEstablished = state.presence === 'inside' && state.establishedInside;
  if (wasEstablished && allowed('leave', state, fix.atMs, options)) {
    return {
      state: {
        presence: 'outside',
        insideSinceMs: null,
        lastFiredAtMs: { ...state.lastFiredAtMs, leave: fix.atMs },
        establishedInside: false,
        arrivedFromOutside: false,
      },
      fired: 'leave',
    };
  }

  return {
    state: {
      presence: 'outside',
      insideSinceMs: null,
      lastFiredAtMs: state.lastFiredAtMs,
      establishedInside: false,
      arrivedFromOutside: false,
    },
    fired: null,
  };
}

function allowed(
  trigger: GeofenceTrigger,
  state: GeofenceState,
  nowMs: number,
  options: GeofenceOptions,
): boolean {
  const last = state.lastFiredAtMs[trigger];
  if (last === undefined) return true;
  // A clock that went backwards reads as "no time has passed", which
  // suppresses rather than fires. For a reminder, a late one beats a
  // duplicate at three in the morning.
  return nowMs - last >= options.cooldownMs;
}

/** Keep a radius inside what a radius can usefully mean. */
export function clampRadius(metres: number): number {
  // Only NaN is meaningless. An infinity is a number with a direction, and
  // clamping it lands on the bound it was heading for.
  if (Number.isNaN(metres)) return DEFAULT_RADIUS_M;
  if (metres === Infinity) return MAX_RADIUS_M;
  if (metres === -Infinity) return MIN_RADIUS_M;
  return Math.min(MAX_RADIUS_M, Math.max(MIN_RADIUS_M, Math.round(metres)));
}
