/**
 * A position, and the distance between two of them.
 *
 * What is left of `geofence.ts` after Android turned out to do the fencing.
 *
 * That file held a presence machine — accuracy gating, hysteresis, a dwell
 * timer, and a rule against transitioning out of `unknown` — which existed to
 * turn a stream of positions into arrivals and departures. It was written
 * before the platform API had been read properly, and
 * `Location.startGeofencingAsync` does the same job in the OS for nearly no
 * battery, with the app killed, which is the only case a place reminder is
 * for. It could not even be kept as a filter on top: a geofence event carries
 * the region that was crossed and not a position, so there is nothing for
 * hysteresis to be applied to.
 *
 * The reasoning in it was right about the problem and wrong about who solves
 * it, and it is in the history at `cf506e3` if Android's geofencing turns out
 * too noisy on the phones this ships to.
 *
 * Renamed rather than left as `geofence.ts`, because a file called that with
 * no geofencing in it costs the next reader the time it takes to find out.
 */

export interface Coordinates {
  latitude: number;
  longitude: number;
}

/**
 * One position, as the platform reported it.
 *
 * `accuracyM` is the radius the platform is confident within, and it is
 * `Infinity` rather than null or zero when unknown — see `toFix` in
 * `capture.ts`. Zero would read as a perfect fix, which is the one value that
 * could let something act on a reading that says nothing.
 */
export interface Fix extends Coordinates {
  accuracyM: number;
  /** When the fix was taken, not when it arrived. */
  atMs: number;
}

/**
 * Metres between two points, by the haversine formula.
 *
 * Spherical rather than ellipsoidal: the error against WGS-84 is about half a
 * percent, which over the distances this is used for — tens to hundreds of
 * metres, to decide whether a live share has moved far enough to be worth
 * publishing — is well under a metre and far inside the accuracy of the fixes
 * going into it.
 */
export function metresBetween(a: Coordinates, b: Coordinates): number {
  const EARTH_RADIUS_M = 6_371_000;
  const toRadians = (degrees: number) => (degrees * Math.PI) / 180;

  const dLat = toRadians(b.latitude - a.latitude);
  const dLon = toRadians(b.longitude - a.longitude);
  const latA = toRadians(a.latitude);
  const latB = toRadians(b.latitude);

  const h =
    Math.sin(dLat / 2) ** 2 + Math.cos(latA) * Math.cos(latB) * Math.sin(dLon / 2) ** 2;
  return 2 * EARTH_RADIUS_M * Math.asin(Math.min(1, Math.sqrt(h)));
}
