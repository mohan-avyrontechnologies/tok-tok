/**
 * The current position reaches the geocoder, as a bias and never as an answer.
 *
 * Reported: "remind me to meet Rahul near Aminpur", said in Hyderabad, did not
 * find Aminpur in Hyderabad. Every part of the machinery for getting that
 * right already existed — `/v1/places/resolve` takes a latitude and longitude,
 * `PlaceNaming.resolve` passes them on, the geocoder turns them into a viewbox
 * that prefers nearby answers without excluding distant ones, and the cache
 * keys on them so one person's Manikonda is not served as another's.
 *
 * The one call site passed nothing. `naming.ask(said)`, no second argument,
 * so `near` was null the whole way down and Nominatim was asked for "Aminpur"
 * with only a country code.
 *
 * ## Why source-level
 *
 * The bug was an omitted argument, and what proves it fixed is that the
 * argument is there. Rendering the card in a test would need a geocoder, a
 * server and a position, and would still not fail for the right reason — the
 * old code rendered perfectly and asked the wrong question. Same reasoning as
 * `background-entry-points.test.ts`.
 *
 * The server half of the guarantee is in `tests/test_places_said.py`, which
 * asserts that the module deciding *which* place a sentence meant cannot see
 * a coordinate at all.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const mobile = join(__dirname, '..', '..');

function source(...parts: string[]): string {
  return readFileSync(join(mobile, ...parts), 'utf-8');
}

describe('asking which place was meant', () => {
  const card = source('components', 'obligations', 'name-the-place.tsx');

  it('passes the current position to the lookup', () => {
    // The fix. Without the argument the lookup is country-wide and the
    // first answer is whatever the geocoder's global ranking prefers.
    expect(card).toContain('searchBias()');
    expect(card).toMatch(/naming\.ask\(said,\s*near\)/);
  });

  it('never calls the lookup without it', () => {
    // The specific regression, stated as the shape it would come back in: a
    // bare `ask(said)` is the bug.
    expect(card).not.toMatch(/naming\.ask\(said\)/);
  });
});

describe('the bias itself', () => {
  const bias = source('lib', 'location', 'bias.ts');

  it('does not ask for permission', () => {
    // A card already on screen must not raise a system dialog: on Android
    // that takes the app out of `active`, which is the event the app lock
    // watches, so prompting here could challenge somebody in the middle of
    // answering the question. A missing bias is a fine answer — the search
    // still finds the place, just not necessarily this one first.
    expect(bias).not.toContain('requestForeground');
    expect(bias).not.toContain('requestBackground');
  });

  it('prefers the free answer', () => {
    // `cachedFix` costs no radio and no wait. A fresh fix is tried only
    // because a phone just opened may have nothing cached, and choosing
    // between localities a hundred kilometres apart does not care whether
    // the phone moved three streets.
    const cached = bias.indexOf('cachedFix(');
    const fresh = bias.indexOf('currentFix(');
    expect(cached).toBeGreaterThan(-1);
    expect(fresh).toBeGreaterThan(-1);
    expect(cached).toBeLessThan(fresh);
  });

  it('gives up quietly when location is not granted', () => {
    expect(bias).toContain("grant !== 'whenInUse' && grant !== 'always'");
    expect(bias).toContain('return undefined');
  });
});

describe('the wire shape', () => {
  const client = source('lib', 'named-places.ts');

  it('sends the coordinates the endpoint expects', () => {
    // Null rather than omitted when there is no bias, which is what the
    // request model accepts — and what makes "no position" a stated answer
    // rather than a missing field.
    expect(client).toContain('latitude: near?.latitude ?? null');
    expect(client).toContain('longitude: near?.longitude ?? null');
  });
});
