/**
 * Which attachments offer to be read, and what the action says.
 *
 * The rendering is not under test — this suite is logic-only by design, see
 * `jest.config.js`. What is worth pinning is the dispatch, because each way of
 * getting it wrong is quiet:
 *
 * - offering nothing on a picture leaves the feature invisible, which is how
 *   chat attachments were for all of Phase 4;
 * - offering it on a voice note produces a model describing an audio waveform,
 *   which is worse than no action;
 * - offering follow-up questions on a file nothing could be read from gives
 *   somebody a box that answers "this file does not say" to everything.
 */

import {
  analysisAction,
  isAnalysable,
  isAnswerable,
  type Analysis,
} from '../attachment-analysis';

function analysis(overrides: Partial<Analysis> = {}): Analysis {
  return {
    id: '01MXXXXXXXXXXXXXXXXXXXXXXX',
    filename: 'bill.pdf',
    summary: 'An invoice for October.',
    key_points: [],
    details: [],
    details_partial: false,
    page_count: 1,
    chunk_count: 3,
    status: 'ready',
    error: null,
    created_at: '2026-10-09T10:00:00Z',
    ...overrides,
  } as Analysis;
}

describe('which attachments offer to be read', () => {
  it('offers to understand a picture', () => {
    // Any picture: a person, a building, a dog, a screenshot. The prompt
    // behind it describes whatever is there rather than only transcribing.
    expect(analysisAction('image')).toBe('Understand this image');
  });

  it('offers to summarise a document', () => {
    expect(analysisAction('document')).toBe('Summarize this document');
  });

  it('offers nothing on a voice note', () => {
    // A voice note's words come from transcription, which is a different
    // pipeline. An action here would return a description of a waveform.
    expect(analysisAction('audio')).toBeNull();
    expect(isAnalysable('audio')).toBe(false);
  });

  it.each(['image', 'document'] as const)('%s is analysable', (kind) => {
    expect(isAnalysable(kind)).toBe(true);
  });

  it('words the two actions differently', () => {
    // "Understand" for a picture and "Summarize" for a document, because they
    // are different requests: one describes something you cannot see, the
    // other shortens something too long to read.
    expect(analysisAction('image')).not.toBe(analysisAction('document'));
  });
});

describe('whether an analysis can be asked questions', () => {
  it('allows questions once it is ready', () => {
    expect(isAnswerable(analysis())).toBe(true);
  });

  it('refuses while it is still being read', () => {
    expect(isAnswerable(analysis({ status: 'processing' }))).toBe(false);
  });

  it('refuses when nothing could be read from the file', () => {
    // A scan the model could not make out, or a picture of nothing. The row is
    // kept so somebody can see it arrived and see why — but a question box
    // over it would answer "this file does not say" to everything.
    expect(
      isAnswerable(
        analysis({
          status: 'failed',
          summary: null,
          chunk_count: 0,
          error: 'No text could be read from this file. It may be a scan.',
        }),
      ),
    ).toBe(false);
  });
});
