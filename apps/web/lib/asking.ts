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
 * ## Why the exchanges live here and nowhere else
 *
 * Nothing on the server stores a question or an answer. That is deliberate and
 * is what keeps one member's questions private from another in a group: there
 * is no row to leak, and the backend has nothing to disclose. The consequence
 * is that the history belongs to this hook, and closing the panel forgets it —
 * which is the honest behaviour rather than a limitation to work around.
 */
import { useCallback, useState } from 'react';

import type { components } from '@toktok/api-client';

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

  return { exchanges, asking, ask, reset };
}
