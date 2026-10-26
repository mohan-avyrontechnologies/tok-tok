/**
 * Where the person is, as context for looking up a name they said.
 *
 * ## The bug this exists for
 *
 * "Remind me to meet Rahul near Aminpur", said in Hyderabad, did not find
 * Aminpur in Hyderabad. Every part of the machinery for getting that right
 * was already built — `/v1/places/resolve` takes a latitude and longitude,
 * `PlaceNaming.resolve` passes them on, the geocoder turns them into a
 * viewbox that biases the search without restricting it, and the cache keys
 * on them so one person's Manikonda is not served as another's.
 *
 * The one call site passed nothing. `naming.ask(said)` with no second
 * argument, so `near` was null all the way down and Nominatim was asked for
 * "Aminpur" with nothing but a country code — which answers with whatever its
 * global ranking prefers among the Aminpurs of India.
 *
 * ## What this is, and firmly is not
 *
 * It is the *context for the search*. It is not the place, it is not a
 * candidate, and nothing here ever becomes the answer: the name came from the
 * sentence, and this only decides which of the places with that name is
 * meant. Confusing the two is the thing the report was about, and the server
 * side of the guarantee is in `core/places_said.py`, which cannot see a
 * coordinate at all.
 *
 * ## Why it never prompts, and never waits long
 *
 * A card that is already on screen asking "which Aminpur?" must not stop to
 * raise a permission dialog. On Android that takes the app out of `active`,
 * which is the event the app lock watches — so a prompt here would risk
 * challenging somebody in the middle of answering a question. And a bias is
 * worth having only if it arrives before the person has read the options: the
 * cached fix is free, and a fresh one is tried only because a phone that has
 * just been opened may have nothing cached.
 *
 * Absent is a perfectly good answer. Without a bias the search is still
 * country-wide and still returns Aminpur — just not necessarily this one
 * first, and the person is being asked anyway.
 */
import { cachedFix, currentFix, currentGrant } from './capture';

/** A coordinate pair in the shape `/v1/places/resolve` takes. */
export interface SearchBias {
  latitude: number;
  longitude: number;
}

/**
 * How stale a cached position may be and still be worth using as a bias.
 *
 * Ten minutes, which is far looser than anything else in this app asks for.
 * A pin dropped on a map wants a fresh fix; choosing between two localities
 * a hundred kilometres apart does not care whether the phone moved three
 * streets since.
 */
export const BIAS_MAX_AGE_MS = 10 * 60_000;

/**
 * The current position, if it can be had cheaply and without asking.
 *
 * Returns undefined when location has not been granted, when nothing is
 * cached and no fresh fix arrives, or on any failure at all. Every one of
 * those is ordinary and none of them is worth telling anybody about: the
 * lookup goes ahead without a bias.
 */
export async function searchBias(): Promise<SearchBias | undefined> {
  try {
    const grant = await currentGrant();
    if (grant !== 'whenInUse' && grant !== 'always') {
      // Not asked here. See the note above about permission dialogs and the
      // app lock — and about this being a nicety rather than a requirement.
      // eslint-disable-next-line no-console
      console.log(`[places] no search bias: location is '${grant}'`);
      return undefined;
    }

    const cached = await cachedFix(BIAS_MAX_AGE_MS);
    if (cached) return { latitude: cached.latitude, longitude: cached.longitude };

    const fresh = await currentFix();
    if (fresh.ok) return { latitude: fresh.value.latitude, longitude: fresh.value.longitude };

    // eslint-disable-next-line no-console
    console.log(`[places] no search bias: ${fresh.why}`);
    return undefined;
  } catch {
    return undefined;
  }
}
