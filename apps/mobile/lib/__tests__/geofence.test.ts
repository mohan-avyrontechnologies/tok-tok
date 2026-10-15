/**
 * Arriving and leaving, which is not the same question as where you are.
 *
 * Every case here is a way the naive version — "is the distance less than the
 * radius" — misbehaves on a real phone, and none of them is reproducible
 * without driving somewhere. They are the reason the module has four rules
 * instead of one comparison.
 */
import {
  DEFAULT_OPTIONS,
  INITIAL_STATE,
  MAX_RADIUS_M,
  MIN_RADIUS_M,
  advance,
  accuracyIsUsable,
  clampRadius,
  metresBetween,
  presenceFor,
  type Fix,
  type GeofenceState,
  type Place,
} from '../location/geofence';

const T0 = 1_760_000_000_000;

const OFFICE: Place = {
  id: 'p1',
  label: 'Office',
  kind: 'office',
  // Somewhere in Hyderabad, which is where this product's users are.
  latitude: 17.4435,
  longitude: 78.3772,
  radiusM: 150,
};

/** A fix at a bearing-free offset, by moving latitude only. */
function fixAt(metresNorth: number, over: Partial<Fix> = {}): Fix {
  // 1 degree of latitude is ~111_320 m everywhere, which is exact enough to
  // place a point a known distance away for a test.
  return {
    latitude: OFFICE.latitude + metresNorth / 111_320,
    longitude: OFFICE.longitude,
    accuracyM: 20,
    atMs: T0,
    ...over,
  };
}

describe('measuring distance', () => {
  it('is zero at the same point', () => {
    expect(metresBetween(OFFICE, OFFICE)).toBeCloseTo(0, 5);
  });

  it('matches a known offset within a metre', () => {
    // 100 m north. Haversine rather than a flat approximation, because the
    // error in treating degrees as planar grows with latitude and "small"
    // is not a word that belongs near a 150 m circle.
    expect(metresBetween(OFFICE, fixAt(100))).toBeGreaterThan(99);
    expect(metresBetween(OFFICE, fixAt(100))).toBeLessThan(101);
  });

  it('is symmetric', () => {
    const a = fixAt(250);
    expect(metresBetween(OFFICE, a)).toBeCloseTo(metresBetween(a, OFFICE), 6);
  });
});

describe('believing a fix at all', () => {
  it('accepts one at least as precise as the circle', () => {
    expect(accuracyIsUsable(fixAt(0, { accuracyM: 150 }), OFFICE)).toBe(true);
  });

  it('refuses one vaguer than the circle', () => {
    // A fix good to 500 m says nothing about a 150 m radius. Firing on it
    // would be firing on a guess.
    expect(accuracyIsUsable(fixAt(0, { accuracyM: 500 }), OFFICE)).toBe(false);
  });

  it('refuses a fix that cannot say how wrong it is', () => {
    expect(accuracyIsUsable(fixAt(0, { accuracyM: -1 }), OFFICE)).toBe(false);
    expect(accuracyIsUsable(fixAt(0, { accuracyM: NaN }), OFFICE)).toBe(false);
    expect(accuracyIsUsable(fixAt(0, { accuracyM: Infinity }), OFFICE)).toBe(false);
  });

  it('reports an unusable fix as unknown rather than outside', () => {
    // The distinction that matters: "I do not know" must not read as "they
    // left", or a walk into a building fires a leave reminder.
    expect(presenceFor(OFFICE, fixAt(0, { accuracyM: 900 }), 'inside')).toBe('unknown');
  });
});

describe('the boundary, from both sides', () => {
  it('is the radius on the way in', () => {
    expect(presenceFor(OFFICE, fixAt(140), 'outside')).toBe('inside');
    expect(presenceFor(OFFICE, fixAt(160), 'outside')).toBe('outside');
  });

  it('is wider on the way out', () => {
    // 160 m is outside when arriving and still inside when leaving, because
    // the exit circle is 150 x 1.25 = 187.5 m. A phone sitting still at the
    // edge otherwise produces an arrive/leave pair every few seconds, each
    // one a notification.
    expect(presenceFor(OFFICE, fixAt(160), 'inside')).toBe('inside');
    expect(presenceFor(OFFICE, fixAt(200), 'inside')).toBe('outside');
  });
});

describe('arriving', () => {
  function walkIn(opts: { dwellFor: number; from?: GeofenceState }) {
    let state = opts.from ?? { ...INITIAL_STATE, presence: 'outside' as const };
    // One fix outside, then inside, then inside again after the dwell.
    let result = advance(OFFICE, fixAt(400, { atMs: T0 }), state);
    state = result.state;
    result = advance(OFFICE, fixAt(20, { atMs: T0 + 1_000 }), state);
    state = result.state;
    const firstFired = result.fired;
    result = advance(OFFICE, fixAt(20, { atMs: T0 + 1_000 + opts.dwellFor }), state);
    return { firstFired, fired: result.fired, state: result.state };
  }

  it('does not fire on the first fix inside', () => {
    // Driving past a place is indistinguishable from reaching it on one
    // fix. The difference is whether you are still there a minute later.
    const { firstFired } = walkIn({ dwellFor: 0 });
    expect(firstFired).toBeNull();
  });

  it('fires once the dwell has passed', () => {
    const { fired } = walkIn({ dwellFor: DEFAULT_OPTIONS.dwellMs });
    expect(fired).toBe('arrive');
  });

  it('does not fire for somebody driving through', () => {
    // In and out again well inside the dwell window: a road that runs
    // through the circle, which is the common case for an office on a main
    // road.
    let state: GeofenceState = { ...INITIAL_STATE, presence: 'outside' };
    for (const [metres, at] of [
      [20, T0],
      [20, T0 + 20_000],
      [400, T0 + 40_000],
    ] as const) {
      const result = advance(OFFICE, fixAt(metres, { atMs: at }), state);
      expect(result.fired).toBeNull();
      state = result.state;
    }
  });

  it('does not fire when the fence is created at the place', () => {
    /**
     * The case that makes "no transition from unknown" a rule rather than a
     * detail. Somebody sets "remind me when I reach the office" while
     * sitting at the office. There has been no arrival — the first thing
     * this ever learns about a place is a state, not a change — and firing
     * here would make the feature useless the moment it is set up.
     */
    let state = INITIAL_STATE;
    let result = advance(OFFICE, fixAt(10, { atMs: T0 }), state);
    expect(result.fired).toBeNull();
    state = result.state;
    result = advance(OFFICE, fixAt(10, { atMs: T0 + DEFAULT_OPTIONS.dwellMs + 1 }), state);
    expect(result.fired).toBeNull();
  });
});

describe('leaving', () => {
  function settledInside(): GeofenceState {
    return {
      presence: 'inside',
      insideSinceMs: T0,
      lastFiredAtMs: {},
      establishedInside: true,
      arrivedFromOutside: true,
    };
  }

  it('fires on crossing the wider circle', () => {
    const result = advance(OFFICE, fixAt(400, { atMs: T0 + 60_000 }), settledInside());
    expect(result.fired).toBe('leave');
  });

  it('needs no dwell of its own', () => {
    // Crossing the exit circle already takes real movement — that is what
    // the hysteresis gap buys — so a second waiting period would only
    // delay a reminder somebody is driving away from.
    const result = advance(OFFICE, fixAt(400, { atMs: T0 + 1 }), settledInside());
    expect(result.fired).toBe('leave');
  });

  it('does not fire inside the hysteresis gap', () => {
    const result = advance(OFFICE, fixAt(170, { atMs: T0 + 60_000 }), settledInside());
    expect(result.fired).toBeNull();
    expect(result.state.presence).toBe('inside');
  });

  it('does not fire for somebody who was never inside', () => {
    const result = advance(OFFICE, fixAt(900, { atMs: T0 }), INITIAL_STATE);
    expect(result.fired).toBeNull();
  });
});

describe('not firing the same thing twice', () => {
  it('holds off a second arrival inside the cooldown', () => {
    // A genuine walk out and back — to a car, to lunch — is two real
    // crossings and one reminder anybody wants.
    let state: GeofenceState = {
      presence: 'inside',
      insideSinceMs: T0,
      lastFiredAtMs: { arrive: T0 },
      establishedInside: true,
      arrivedFromOutside: true,
    };
    state = advance(OFFICE, fixAt(400, { atMs: T0 + 60_000 }), state).state;
    state = advance(OFFICE, fixAt(10, { atMs: T0 + 120_000 }), state).state;
    const result = advance(
      OFFICE,
      fixAt(10, { atMs: T0 + 120_000 + DEFAULT_OPTIONS.dwellMs }),
      state,
    );
    expect(result.fired).toBeNull();
  });

  it('allows it again once the cooldown has passed', () => {
    const start = T0 + DEFAULT_OPTIONS.cooldownMs + 60_000;
    let state: GeofenceState = {
      presence: 'outside',
      insideSinceMs: null,
      lastFiredAtMs: { arrive: T0 },
      establishedInside: false,
      arrivedFromOutside: false,
    };
    state = advance(OFFICE, fixAt(10, { atMs: start }), state).state;
    const result = advance(
      OFFICE,
      fixAt(10, { atMs: start + DEFAULT_OPTIONS.dwellMs }),
      state,
    );
    expect(result.fired).toBe('arrive');
  });

  it('suppresses rather than fires when the clock goes backwards', () => {
    // A late reminder beats a duplicate at three in the morning.
    const state: GeofenceState = {
      presence: 'inside',
      insideSinceMs: T0,
      lastFiredAtMs: { leave: T0 + 60_000 },
      establishedInside: true,
      arrivedFromOutside: true,
    };
    const result = advance(OFFICE, fixAt(400, { atMs: T0 }), state);
    expect(result.fired).toBeNull();
  });
});

describe('a vague fix in the middle of a visit', () => {
  it('does not restart the dwell', () => {
    /**
     * Somebody walks into their office and the fixes immediately get worse,
     * because they are indoors. Treating each vague fix as "left" would
     * mean the dwell never completes and the reminder never fires — on
     * exactly the phones that spend the most time inside buildings.
     */
    let state: GeofenceState = { ...INITIAL_STATE, presence: 'outside' };
    state = advance(OFFICE, fixAt(10, { atMs: T0 }), state).state;
    state = advance(OFFICE, fixAt(10, { atMs: T0 + 30_000, accuracyM: 800 }), state).state;
    expect(state.presence).toBe('inside');
    expect(state.insideSinceMs).toBe(T0);

    const result = advance(OFFICE, fixAt(10, { atMs: T0 + DEFAULT_OPTIONS.dwellMs }), state);
    expect(result.fired).toBe('arrive');
  });
});

describe('what a radius may be', () => {
  it('refuses to be tighter than consumer GPS', () => {
    // Anything smaller does not describe a place, it describes a spot the
    // phone wanders in and out of while sitting on a desk.
    expect(clampRadius(5)).toBe(MIN_RADIUS_M);
    expect(clampRadius(0)).toBe(MIN_RADIUS_M);
    expect(clampRadius(-100)).toBe(MIN_RADIUS_M);
  });

  it('refuses to be a city', () => {
    expect(clampRadius(50_000)).toBe(MAX_RADIUS_M);
  });

  it('keeps a sensible one', () => {
    expect(clampRadius(150)).toBe(150);
    expect(clampRadius(150.4)).toBe(150);
  });

  it('defaults rather than propagating nonsense', () => {
    expect(clampRadius(NaN)).toBeGreaterThanOrEqual(MIN_RADIUS_M);
    expect(clampRadius(Infinity)).toBe(MAX_RADIUS_M);
  });
});
