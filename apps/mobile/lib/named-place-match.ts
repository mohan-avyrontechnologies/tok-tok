/**
 * Deciding what to do with a place a task named, in one place.
 *
 * ## The bug this is extracted for
 *
 * "Meet friend Rahul near Hitec City on the way to the office" was saved as
 * "When I am near **Home**". The extraction had done its job — `place_text`
 * on that row reads "Hitec City" — and the picker attached Home anyway,
 * because Home was the only saved place and the card took one saved place to
 * mean no choice to make.
 *
 * That rule was fixed once, in `remind-where.tsx`, which is the picker on the
 * row of a live task. The *suggestion card* is a second copy of the same
 * decision and never got it — and the suggestion card is where a task from a
 * recording is confirmed, so it is the one that runs first and the one that
 * did the damage. Two copies of a decision is how a fix lands on one of them.
 *
 * So the decision lives here now and both callers ask it.
 *
 * ## The three answers
 *
 * **A saved place.** "home" and "the office" are not geocoding questions —
 * sent to a geocoder they come back with a town in Michigan — and this
 * person's own saved places are the right answer. Matching the words to a
 * `kind` is the same rule the server applies in `core/places_said.py`.
 *
 * **Ask.** A locality name like "Hitec City" has to be looked up and chosen
 * once, by the person. Never guessed at, and never quietly replaced by
 * whichever place happened to be the only saved one.
 *
 * **Nothing named.** Only here is one saved place a reasonable default: with
 * Home saved and nothing else and the task naming nowhere, Home is what they
 * meant.
 */
import type { Place } from './places';

/** Words that mean somewhere this person has saved rather than a locality. */
const HOME_WORDS = ['home', 'my home', 'my house', 'the house', 'my place'];
const OFFICE_WORDS = ['the office', 'my office', 'office', 'work', 'my work'];

/**
 * Which saved place a name points at, or null for a name to look up.
 *
 * Mirrors `points_at_a_saved_place` on the server. Kept in step by being
 * short and by both sides naming the other.
 */
export function savedPlaceFor(name: string | null, places: Place[]): Place | null {
  const tidy = (name ?? '').trim().toLowerCase().replace(/\s+/g, ' ');
  if (!tidy) return null;

  const kind = HOME_WORDS.includes(tidy)
    ? 'home'
    : OFFICE_WORDS.includes(tidy)
      ? 'office'
      : null;
  if (kind === null) return null;
  return places.find((place) => place.kind === kind) ?? null;
}

/**
 * Whether the place attached to a task is an answer to the words it named.
 *
 * Two ways it can be. The words point at a saved kind and that is the place
 * — "home" with Home attached. Or the place was looked up from these very
 * words, which shows in its label: a confirmed "Hitec City" is stored as
 * "Hitec City, Serilingampally, Hyderabad".
 *
 * Anything else is a mismatch, and a mismatch is worth offering to correct.
 * The row this was written for says "Meet friend Rahul near Hitec City on
 * the way to the office" and reminds at **Home** — and until now the offer
 * to look the place up disappeared the moment any place was attached, so the
 * one row that most needed fixing was the one that could not be.
 */
function answersTheWords(attached: Place, words: string, places: Place[]): boolean {
  if (savedPlaceFor(words, places)?.id === attached.id) return true;
  const label = attached.label.toLowerCase();
  const said = words.toLowerCase().replace(/\s+/g, ' ').trim();
  return label.includes(said);
}

/** What a task's named place means for the picker. */
export interface NamedPlaceDecision {
  /** The words the task named, when it named somewhere and has no place yet. */
  named: string | null;
  /**
   * The words to offer a lookup for, whether or not a place is attached.
   *
   * Non-null when the task named somewhere and no place answers it. This is
   * what lets a task already pointed at the wrong door be repaired.
   */
  askAbout: string | null;
  /** The attached place that does not answer the words, when there is one. */
  mismatched: Place | null;
  /** A saved place those words point at — "home" with a Home saved. */
  saved: Place | null;
  /**
   * Whether the person has to be asked which place these words mean.
   *
   * True for a locality nobody has resolved yet. This is what must never be
   * answered by picking the only saved place: being wrong here is a reminder
   * pointed at the wrong door, which looks exactly like a working feature.
   */
  mustAsk: boolean;
  /**
   * A place that can be used without asking anything.
   *
   * The saved place the words point at, or — only when the task named
   * nowhere at all — the single saved place.
   */
  obvious: Place | null;
}

export function decideNamedPlace(
  item: { place_id?: string | null; place_text?: string | null },
  places: Place[],
): NamedPlaceDecision {
  const words = item.place_text?.trim() || null;
  const attached = item.place_id ? (places.find((p) => p.id === item.place_id) ?? null) : null;

  // Only while there is no place yet. Once answered the task has a
  // `place_id` like any other and the ordinary picker is the right tool.
  const named = item.place_id ? null : words;
  const saved = savedPlaceFor(named, places);
  const mustAsk = named !== null && saved === null;
  const obvious = saved ?? (named === null && places.length === 1 ? places[0]! : null);

  // A place is attached and it is not an answer to what the task said. The
  // lookup stays on offer so the row can be put right.
  const mismatched =
    attached !== null && words !== null && !answersTheWords(attached, words, places)
      ? attached
      : null;
  const askAbout = mustAsk ? named : mismatched !== null ? words : null;

  return { named, askAbout, mismatched, saved, mustAsk, obvious };
}
