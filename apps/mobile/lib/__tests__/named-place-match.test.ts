/**
 * One saved place is a choice when the task named nowhere, and a guess when
 * it named somewhere.
 *
 * Reported with a screenshot: "Meet friend Rahul near Hitec City on the way
 * to the office" was saved as "**When I am near Home**". The extraction had
 * done its job — `place_text` on that row reads "Hitec City" — and the card
 * attached Home anyway, because Home was the only saved place and one saved
 * place was treated as no choice to make.
 *
 * That rule had been corrected once, in `remind-where.tsx`, which is the
 * picker on the row of a live task. The *suggestion card* is a second copy of
 * the same decision and never got the correction — and the suggestion card is
 * where a task from a recording is confirmed, so it is the one that ran first
 * and the one that did the damage.
 *
 * Two copies of a decision is how a fix lands on one of them. The decision is
 * shared now, and this is the file that holds it to its promises.
 */
import { decideNamedPlace, savedPlaceFor } from '../named-place-match';
import type { Place } from '../places';

function place(id: string, label: string, kind: string): Place {
  return { id, label, kind, latitude: 0, longitude: 0, radius_m: 150 } as unknown as Place;
}

const HOME = place('home-1', 'Home', 'home');
const OFFICE = place('office-1', 'Office', 'office');
const HITEC = place('hitec-1', 'Hitec City, Serilingampally, Hyderabad', 'mentioned');

describe('a task that named a place', () => {
  it('is never attached to the only saved place', () => {
    // The reported bug, in one assertion.
    const decision = decideNamedPlace({ place_text: 'Hitec City' }, [HOME]);

    expect(decision.obvious).toBeNull();
    expect(decision.mustAsk).toBe(true);
    expect(decision.askAbout).toBe('Hitec City');
  });

  it('is not attached to the only saved place even when there are several', () => {
    const decision = decideNamedPlace({ place_text: 'Hitec City' }, [HOME, OFFICE]);

    expect(decision.obvious).toBeNull();
    expect(decision.mustAsk).toBe(true);
  });
});

describe('a task that named nowhere', () => {
  it('takes the only saved place without asking', () => {
    // Still true, and worth keeping: with Home saved and nothing else and
    // the task naming nowhere, Home is what they meant. Being wrong costs
    // one more tap rather than a reminder at the wrong door.
    const decision = decideNamedPlace({ place_text: null }, [HOME]);

    expect(decision.obvious).toBe(HOME);
    expect(decision.mustAsk).toBe(false);
  });

  it('asks when there is more than one', () => {
    const decision = decideNamedPlace({ place_text: null }, [HOME, OFFICE]);

    expect(decision.obvious).toBeNull();
  });
});

describe('words that mean a place already saved', () => {
  it('"home" is Home and is not a geocoding question', () => {
    // Sent to a geocoder, "home" comes back with a town in Michigan. The
    // right answer is this person's own places list — the same rule the
    // server applies in `core/places_said.py`.
    const decision = decideNamedPlace({ place_text: 'home' }, [HOME, OFFICE]);

    expect(decision.saved).toBe(HOME);
    expect(decision.obvious).toBe(HOME);
    expect(decision.mustAsk).toBe(false);
  });

  it('"the office" is the Office', () => {
    expect(savedPlaceFor('the office', [HOME, OFFICE])).toBe(OFFICE);
  });

  it('but asks when they have not saved that one', () => {
    // Nothing to point at, so there is nothing to assume. The card says so
    // rather than attaching whichever place exists.
    const decision = decideNamedPlace({ place_text: 'home' }, [OFFICE]);

    expect(decision.saved).toBeNull();
    expect(decision.mustAsk).toBe(true);
  });

  it('a locality is not matched by words', () => {
    expect(savedPlaceFor('Hitec City', [HOME, OFFICE, HITEC])).toBeNull();
  });
});

describe('a place already attached', () => {
  it('is left alone when it answers the words', () => {
    const decision = decideNamedPlace(
      { place_id: HITEC.id, place_text: 'Hitec City' },
      [HOME, HITEC],
    );

    expect(decision.mismatched).toBeNull();
    expect(decision.askAbout).toBeNull();
  });

  it('is left alone when the words point at it', () => {
    const decision = decideNamedPlace({ place_id: HOME.id, place_text: 'home' }, [HOME]);

    expect(decision.mismatched).toBeNull();
  });

  it('can still be corrected when it does not', () => {
    /**
     * The row from the screenshot: "near Hitec City", reminding at Home.
     *
     * The offer to look the place up used to disappear the moment any place
     * was attached — so the one row that most needed fixing was the one
     * that could not be, short of cancelling the task and recording it
     * again.
     */
    const decision = decideNamedPlace(
      { place_id: HOME.id, place_text: 'Hitec City' },
      [HOME],
    );

    expect(decision.mismatched).toBe(HOME);
    expect(decision.askAbout).toBe('Hitec City');
  });

  it('says nothing when the task named nowhere', () => {
    // A place chosen by hand for a task that named none is not a mismatch.
    const decision = decideNamedPlace({ place_id: HOME.id, place_text: null }, [HOME]);

    expect(decision.mismatched).toBeNull();
    expect(decision.askAbout).toBeNull();
  });
});

describe('the picker does not decide for itself', () => {
  it('asks the shared question', () => {
    /**
     * This checked two files. There is one now.
     *
     * The bug was two copies of one rule with the fix applied to only one of
     * them — the suggestion card and the row picker — and the card is gone:
     * nothing is proposed any more, so the "To confirm" section and
     * everything on it went with it. The server picks the place when the task
     * is created, and the row's picker is what corrects it.
     *
     * Still asserted at source level, because the defect was duplication: a
     * future second caller reasoning about `places.length === 1` on its own
     * is the same mistake again.
     */
    const { readFileSync } = require('node:fs') as typeof import('node:fs');
    const { join } = require('node:path') as typeof import('node:path');
    const root = join(__dirname, '..', '..');

    const source = readFileSync(join(root, 'components', 'obligations', 'remind-where.tsx'), 'utf-8');

    expect(source).toContain('decideNamedPlace');
    expect(source).not.toMatch(/places\.length === 1\s*\)\s*\{\s*setPlaceId/);
  });
});
