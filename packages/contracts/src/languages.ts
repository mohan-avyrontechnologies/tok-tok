/**
 * The languages Tok-Tok works in, for the clients.
 *
 * Mirrors `REGISTRY` and `normalise` in `core/languages.py`, which is the
 * authority. A Python test compares the two, because the ways they can
 * disagree are all silent: a client offering a language the server does not
 * know gives somebody a setting that cannot work, and a client that cannot
 * normalise "te" the way the server does decides a message needs translating
 * when it is already in the reader's language.
 *
 * **This is not for the picker.** The sign-up and profile controls fetch
 * `GET /v1/languages`, and should keep doing it: a list typed into a client
 * drifts from the list the API accepts, and that failure is a sign-up
 * rejected for a language the form offered. That endpoint exists precisely
 * to prevent this file from becoming the source of truth for what is on
 * offer.
 *
 * What it is for is the decisions a client has to make *without* asking —
 * synchronously, per message, offline, and before anyone has signed in:
 *
 * - `sameLanguage`, on every incoming message, to decide whether the
 *   rendering it arrived with is the one this reader wanted.
 * - labels for the Android notification channels, which are created at
 *   launch, from a background process, with no session and no network.
 *
 * It also replaces copies that had already accumulated: the recordings
 * screen, the call-import screen, and the announcement channels each kept
 * their own list. Three copies of a set that governs what a person reads is
 * three places for a fourth language to be forgotten.
 *
 * The labels are the native names on purpose. A list of language names in
 * English is no use to somebody looking for the one they actually read in,
 * which is precisely the moment they need this control.
 */

export interface LanguageChoice {
  /** BCP-47, regional. "hi-IN" and "hi" are one language, but a recogniser
   *  tuned for Indian Hindi is not a generic one. */
  tag: string;
  /** What English calls it — for admin surfaces and nothing a user reads. */
  name: string;
  /** What speakers call it. This is the one to put on a button. */
  nativeName: string;
}

export const LANGUAGES: readonly LanguageChoice[] = [
  // English first, because it is the fallback when a tag resolves to nothing.
  { tag: 'en-IN', name: 'English', nativeName: 'English' },
  { tag: 'hi-IN', name: 'Hindi', nativeName: 'हिन्दी' },
  { tag: 'te-IN', name: 'Telugu', nativeName: 'తెలుగు' },
];

export const DEFAULT_LANGUAGE = 'en-IN';

/**
 * Bare codes and common variants, onto the registry entry.
 *
 * A recogniser reports "te"; a browser reports "en-US". Neither is an
 * unknown language, and treating them as one sends a reader through a
 * translator to be handed back their own words.
 */
const ALIASES: Record<string, string> = {
  en: 'en-IN',
  'en-us': 'en-IN',
  'en-gb': 'en-IN',
  eng: 'en-IN',
  hi: 'hi-IN',
  hin: 'hi-IN',
  te: 'te-IN',
  tel: 'te-IN',
};

/**
 * Whatever arrived, as a tag this product knows.
 *
 * Falls back to the default rather than throwing: an unrecognised language
 * on an incoming message should degrade to English, not break a thread.
 */
export function normaliseLanguage(tag: string | null | undefined): string {
  if (!tag) return DEFAULT_LANGUAGE;

  const cleaned = tag.trim().replace(/_/g, '-');
  if (LANGUAGES.some((language) => language.tag === cleaned)) return cleaned;

  const lowered = cleaned.toLowerCase();
  const exact = LANGUAGES.find((language) => language.tag.toLowerCase() === lowered);
  if (exact) return exact.tag;
  if (ALIASES[lowered]) return ALIASES[lowered];

  // "te-IN-Telu" or similar: try the primary subtag on its own.
  const primary = lowered.split('-')[0]!;
  return ALIASES[primary] ?? DEFAULT_LANGUAGE;
}

/**
 * Whether two tags mean the same language.
 *
 * What decides whether a message needs translating at all — "te" and "te-IN"
 * do not.
 */
export function sameLanguage(
  left: string | null | undefined,
  right: string | null | undefined,
): boolean {
  return normaliseLanguage(left) === normaliseLanguage(right);
}

/** What to call a language on screen, in its own script. */
export function languageLabel(tag: string | null | undefined): string {
  const normalised = normaliseLanguage(tag);
  return LANGUAGES.find((language) => language.tag === normalised)?.nativeName ?? normalised;
}
