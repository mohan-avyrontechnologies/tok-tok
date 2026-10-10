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
  grounded: boolean;
  sources: { title: string; uri: string }[];
}

/** The shape a live answer arrives in, which the screens already render. */
export interface DisplayedAnswer {
  found: boolean;
  answer: string;
  quotes: string[];
  passages: never[];
  grounded: boolean;
  sources: { title: string; uri: string }[];
  asked_back: string;
}

/**
 * The answer half of a stored exchange, in the shape a live one has.
 *
 * `answer` becomes a string because the renderers take a string; the
 * emptiness is carried by `found`, which is the field that actually means
 * something.
 */
export function answerFromStored(stored: StoredExchange): DisplayedAnswer {
  // A stored row already distinguishes the two kinds of "not found", and
  // the distinction is readable without a column of its own.
  //
  // A document that did not answer is stored with `answer` NULL. A
  // photograph we could not identify is stored with `found` false and the
  // clarifying question *as* the answer — because that question is what the
  // person was shown and what a replayed history has to show again. So a
  // not-found row that nonetheless has text in it is an asked-back row.
  //
  // Getting this wrong is not cosmetic: it would redraw "Is it a Nexon or a
  // Punch?" as "This document does not say", turning a question somebody
  // could answer into a dead end.
  const askedBack = !stored.found && stored.answer ? stored.answer : '';

  return {
    found: stored.found,
    answer: askedBack ? '' : (stored.answer ?? ''),
    quotes: stored.quotes,
    // Deliberately empty rather than omitted: the field exists on a live
    // answer, and a caller that spreads one into the other should not get
    // `undefined` where it expects a list.
    passages: [],
    grounded: stored.grounded,
    sources: stored.sources,
    asked_back: askedBack,
  };
}
