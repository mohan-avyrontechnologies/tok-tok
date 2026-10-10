/**
 * Turning a stored question back into one the screen can draw.
 *
 * Shared because both clients reload the same history and have to redraw it
 * identically, and because the conversion has two traps in it that are easy
 * to fall into separately on two platforms.
 *
 * **Passages are gone.** A live answer carries the chunks retrieval
 * returned, so somebody can check the answer against them while they are
 * looking at it. Those are not stored — several kilobytes per question, to
 * redraw a conversation — so a reloaded exchange has an empty list. The
 * screen must treat that as "not kept" rather than "none were found", which
 * is why this returns the same shape as a live answer instead of a narrower
 * one that every caller would have to branch on.
 *
 * **A null answer is not a blank.** When the document does not say, the
 * stored answer is NULL and `found` is false. Rendering `answer ?? ''` puts
 * an empty bubble on screen where "This file does not say" belongs — which
 * reads as something having gone wrong rather than as the ordinary outcome
 * it is. `found` is the field that decides, and it is stored precisely so a
 * reloaded history can tell the difference.
 */

/** One row of `document_questions`, as the API returns it. */
export interface StoredExchange {
  id: string;
  question: string;
  answer: string | null;
  found: boolean;
  quotes: string[];
}

/** The shape a live answer arrives in, which the screens already render. */
export interface DisplayedAnswer {
  found: boolean;
  answer: string;
  quotes: string[];
  passages: never[];
}

/**
 * The answer half of a stored exchange, in the shape a live one has.
 *
 * `answer` becomes a string because the renderers take a string; the
 * emptiness is carried by `found`, which is the field that actually means
 * something.
 */
export function answerFromStored(stored: StoredExchange): DisplayedAnswer {
  return {
    found: stored.found,
    answer: stored.answer ?? '',
    quotes: stored.quotes,
    // Deliberately empty rather than omitted: the field exists on a live
    // answer, and a caller that spreads one into the other should not get
    // `undefined` where it expects a list.
    passages: [],
  };
}
