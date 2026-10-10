/**
 * Redrawing a stored exchange the way the live one was drawn.
 *
 * Shared between both platforms, tested here because this is the only jest
 * runner in the repository. Three things get lost in this conversion if
 * nobody is watching, and each produces a different wrong screen:
 *
 * - a null answer rendered as a blank bubble instead of "does not say";
 * - a clarifying question redrawn as "this document does not say", which
 *   turns a question somebody could answer into a dead end;
 * - a looked-up price redrawn with no sources, which is exactly the
 *   remembered-price failure the grounding exists to prevent, arriving by
 *   the back door on reload.
 */

import { answerFromStored, type StoredExchange } from '@toktok/contracts';

function stored(overrides: Partial<StoredExchange> = {}): StoredExchange {
  return {
    id: '01MXXXXXXXXXXXXXXXXXXXXXXX',
    question: 'What is the rent?',
    answer: 'Eighteen thousand five hundred.',
    found: true,
    quotes: ['Monthly rent 18,500'],
    grounded: false,
    sources: [],
    ...overrides,
  };
}

describe('an answer the document gave', () => {
  it('comes back as found, with its quotes', () => {
    const answer = answerFromStored(stored());
    expect(answer.found).toBe(true);
    expect(answer.answer).toBe('Eighteen thousand five hundred.');
    expect(answer.quotes).toEqual(['Monthly rent 18,500']);
  });

  it('has no passages, because none were kept', () => {
    // Several kilobytes per question, stored to redraw a conversation,
    // would be the wrong trade. The screen must read this as "not kept"
    // rather than "none were found".
    expect(answerFromStored(stored()).passages).toEqual([]);
  });
});

describe('a question the document could not answer', () => {
  const unanswered = stored({ found: false, answer: null, quotes: [] });

  it('is not found', () => {
    expect(answerFromStored(unanswered).found).toBe(false);
  });

  it('has an empty answer rather than a null one', () => {
    // The renderers take a string. The emptiness is carried by `found`.
    expect(answerFromStored(unanswered).answer).toBe('');
  });

  it('is not mistaken for a clarifying question', () => {
    expect(answerFromStored(unanswered).asked_back).toBe('');
  });
});

describe('a question asked back', () => {
  /**
   * The case with no column of its own.
   *
   * When a photograph cannot be identified confidently, the clarifying
   * question is stored *as* the answer with `found` false — because that
   * question is what the person was shown and what a replayed history has
   * to show again. So a not-found row that nonetheless has text in it is
   * an asked-back row, and that is how it is recovered.
   */
  const askedBack = stored({
    found: false,
    answer: 'Is it a Nexon or a Punch?',
    quotes: [],
  });

  it('is recovered as a question, not as an answer', () => {
    const answer = answerFromStored(askedBack);
    expect(answer.asked_back).toBe('Is it a Nexon or a Punch?');
  });

  it('leaves the answer empty, so it is not drawn twice', () => {
    expect(answerFromStored(askedBack).answer).toBe('');
  });

  it('stays not-found, because nothing was answered', () => {
    expect(answerFromStored(askedBack).found).toBe(false);
  });
});

describe('an answer that was looked up', () => {
  const lookedUp = stored({
    answer: 'Around ₹12.5 lakh on-road in Pune, as of October 2026.',
    quotes: [],
    grounded: true,
    sources: [{ title: 'CarDekho', uri: 'https://example.com/nexon' }],
  });

  it('stays marked as looked up', () => {
    // The clients draw it differently on purpose. A figure that was checked
    // today and one the file stated are different kinds of claim.
    expect(answerFromStored(lookedUp).grounded).toBe(true);
  });

  it('keeps its sources', () => {
    expect(answerFromStored(lookedUp).sources).toEqual([
      { title: 'CarDekho', uri: 'https://example.com/nexon' },
    ]);
  });

  it('does not become an asked-back question', () => {
    // It is found, so the asked-back rule must not touch it however much
    // text it carries.
    expect(answerFromStored(lookedUp).asked_back).toBe('');
  });
});
