/**
 * Distance between two points.
 *
 * What survives of `geofence.test.ts`. The other thirty tests covered a
 * presence machine — accuracy gating, hysteresis, dwell, a cooldown — which
 * `Location.startGeofencingAsync` made unnecessary: Android watches the
 * boundary in the OS, and a geofence event carries the region rather than a
 * position, so there is nothing left for any of that to be applied to. Both
 * the code and those tests are in the history at `cf506e3`.
 *
 * This much is still load-bearing. `shouldPublish` uses it to decide whether
 * a live share has moved far enough to be worth sending, which is the
 * difference between a track and a stream of duplicate points.
 */
import { metresBetween } from '../location/position';

const OFFICE = { latitude: 17.4435, longitude: 78.3772 };

/** A point `metres` north of the office. One degree of latitude is ~111.32 km. */
function northOf(metres: number) {
  return { latitude: OFFICE.latitude + metres / 111_320, longitude: OFFICE.longitude };
}

describe('metresBetween', () => {
  it('is zero at the same point', () => {
    expect(metresBetween(OFFICE, OFFICE)).toBeCloseTo(0, 5);
  });

  it('matches a known offset within a metre', () => {
    // Haversine is spherical, not ellipsoidal. The error against WGS-84 is
    // about half a percent, which at a hundred metres is well under a metre
    // and far inside the accuracy of the fixes going in.
    expect(metresBetween(OFFICE, northOf(100))).toBeGreaterThan(99);
    expect(metresBetween(OFFICE, northOf(100))).toBeLessThan(101);
  });

  it('is symmetric', () => {
    const a = northOf(250);
    expect(metresBetween(OFFICE, a)).toBeCloseTo(metresBetween(a, OFFICE), 6);
  });

  it('handles a pair far enough apart to catch a sign error', () => {
    // Hyderabad to Bengaluru is about 500 km. A dropped `Math.abs` or a
    // swapped latitude shows up here and nowhere in the hundred-metre cases.
    const bengaluru = { latitude: 12.9716, longitude: 77.5946 };
    const km = metresBetween(OFFICE, bengaluru) / 1000;
    expect(km).toBeGreaterThan(490);
    expect(km).toBeLessThan(520);
  });

  it('does not return NaN for antipodal points', () => {
    // `Math.sqrt` of a float slightly over 1 is where haversine produces NaN,
    // which is why the implementation clamps with `Math.min(1, …)`.
    const here = { latitude: 0, longitude: 0 };
    const opposite = { latitude: 0, longitude: 180 };
    expect(Number.isFinite(metresBetween(here, opposite))).toBe(true);
  });
});
