/**
 * Asking a document questions.
 *
 * Lifted out of the Documents page when chat attachments became answerable
 * too. Two copies of this would have been two places for the same bug, and
 * one of them already had it — see the note on the id below.
 *
 * Takes a document id and nothing else, which is what makes it reusable: a
 * document that came from a message and one uploaded directly are the same
 * thing by the time there is an id for it, and `POST /documents/{id}/ask`
 * does not care which it is.
 *
 * ## Where the exchanges live
 *
 * On the server now, in `document_questions`, one row per question against
 * the person who asked it. They used to live only here, which kept a group
 * member's questions private by having no row to leak — and also meant
 * closing the panel forgot the conversation.
 *
 * The privacy survives the change: every read filters on the caller's id, so
 * two members asking the same attachment different things never see each
 * other. What is gone is the amnesia.
 */
import { useCallback, useEffect, useState } from 'react';

import type { components } from '@toktok/api-client';
import { answerFromStored } from '@toktok/contracts';

import { api, errorMessage } from './api';
import { newId } from './ulid';

export type Answer = components['schemas']['AnswerOut'];

export interface Exchange {
  id: string;
  question: string;
  /** Null while the answer is still coming. */
  answer: Answer | null;
  error: string | null;
}

export function useAsking(documentId: string | null) {
  const [exchanges, setExchanges] = useState<Exchange[]>([]);
  const [asking, setAsking] = useState(false);
  const [loading, setLoading] = useState(false);

  // Load what was asked before.
  //
  // The `stale` flag is not ceremony: opening one document and then another
  // quickly leaves two requests in flight, and without it the slower one
  // can land last and paint the first document's history under the second
  // document's name.
  useEffect(() => {
    if (!documentId) {
      setExchanges([]);
      return;
    }
    let stale = false;
    setLoading(true);
    void (async () => {
      try {
        const result = await api.GET('/v1/documents/{document_id}/questions', {
          params: { path: { document_id: documentId } },
        });
        if (stale) return;
        const stored = result.data?.exchanges ?? [];
        setExchanges(
          stored.map((row) => ({
            id: row.id,
            question: row.question,
            answer: answerFromStored(row),
            error: null,
          })),
        );
      } catch {
        // Leave the panel empty rather than showing an error over a
        // feature that still works: the question box is what matters, and
        // a failed history read must not stand in front of it.
      } finally {
        if (!stale) setLoading(false);
      }
    })();
    return () => {
      stale = true;
    };
  }, [documentId]);

  const ask = useCallback(
    async (question: string) => {
      const trimmed = question.trim();
      if (!trimmed || !documentId) return;

      // A real id rather than `Date.now()`, which the Documents page used:
      // two questions a millisecond apart shared a key, and `settle` then
      // patched both of them with whichever answer came back first.
      const id = newId();
      setExchanges((current) => [...current, { id, question: trimmed, answer: null, error: null }]);
      setAsking(true);

      const settle = (patch: Partial<Exchange>) =>
        setExchanges((current) =>
          current.map((exchange) => (exchange.id === id ? { ...exchange, ...patch } : exchange)),
        );

      try {
        const result = await api.POST('/v1/documents/{document_id}/ask', {
          params: { path: { document_id: documentId } },
          body: { question: trimmed },
        });
        if (result.error || !result.data) {
          settle({ error: errorMessage(result.error, 'That question could not be answered.') });
          return;
        }
        settle({ answer: result.data as Answer });
      } catch {
        settle({ error: 'Could not reach Tok-Tok.' });
      } finally {
        setAsking(false);
      }
    },
    [documentId],
  );

  const reset = useCallback(() => setExchanges([]), []);

  return { exchanges, asking, loading, ask, reset };
}
