/**
 * Documents, on a phone.
 *
 * Upload a file, get back what it is, then ask it things. The server does the
 * reading; this holds the list, the upload and the questions, and keeps the
 * answers beside the question that produced them so a thread of them reads
 * like a conversation rather than a single result that keeps being replaced.
 *
 * Nothing is cached across launches. A document list is small, the person has
 * usually just uploaded the thing they want to ask about, and a stale list
 * showing a document that was deleted on the web is worse than a spinner.
 */

import { useCallback, useEffect, useState } from 'react';
import * as DocumentPicker from 'expo-document-picker';
import { File } from 'expo-file-system';

import type { components } from '@toktok/api-client';
import { CAPTURE_MIME, answerFromStored, capturedPhotoName } from '@toktok/contracts';

import { api, errorMessage, UNREACHABLE } from './api';
import { newId } from './ulid';
import { aroundSystemUi } from './system-ui';

export type DetailKind =
  | 'person'
  | 'organisation'
  | 'date'
  | 'amount'
  | 'identifier'
  | 'contact'
  | 'other';

/** One specific value the document states, copied exactly as printed. */
export interface DocumentDetail {
  label: string;
  value: string;
  kind: DetailKind;
}

// Generated, for the same reason `Answer` is: this was hand-written and did
// not know about `product`, so an identification the server had already made
// could not be drawn.
export type DocumentSummary = components['schemas']['DocumentOut'];

export interface Passage {
  ordinal: number;
  page: number | null;
  content: string;
}

// From the generated client rather than written out here. The hand-written
// copy drifted the moment the server grew `grounded`, `sources` and
// `asked_back`: the fields were on the wire and invisible to every screen,
// which is the quiet half of a duplicated type.
export type Answer = components['schemas']['AnswerOut'];

/** A question and what came back, kept together. */
export interface Exchange {
  id: string;
  question: string;
  answer: Answer | null;
  error: string | null;
}

/** What the server will read. Anything else is refused before it uploads. */
const ACCEPTED = [
  'application/pdf',
  'text/plain',
  'text/markdown',
  'text/csv',
  // Word, Excel and PowerPoint, in their modern zipped forms only. The legacy
  // binary ones are refused by name with an instruction to re-save, so there
  // is no point offering them in a picker.
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  'application/vnd.openxmlformats-officedocument.presentationml.presentation',
  // Read by a vision model into prose, then chunked and answered exactly
  // like a document — so a screenshot can be asked what its error says.
  'image/png',
  'image/jpeg',
  'image/gif',
  'image/webp',
];

export function useDocuments() {
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const { data } = await api.GET('/v1/documents');
      if (data) setDocuments(data.documents as DocumentSummary[]);
    } catch {
      // Leave whatever is on screen. A list that empties itself because one
      // refresh failed is worse than a slightly stale list.
    } finally {
      setLoading(false);
    }
  }, []);

  /**
   * Pick a file and send it.
   *
   * The upload is one multipart request and the server reads the document
   * inside it, so this can take a few seconds on a long PDF — `busy` is what
   * the screen shows meanwhile. Queuing it would return the person to a list
   * with a spinner on it, which is a worse answer than waiting.
   */
  /**
   * Send one local file, whatever chose it.
   *
   * Split out from the picker so a photograph takes exactly this path. The
   * alternative — a second upload function for the camera — is how the two
   * would drift on the parts that are easy to get subtly wrong: the
   * multipart shape, the error sentence, the optimistic insert.
   */
  const send = useCallback(
    async (file: { uri: string; name: string; type: string }): Promise<DocumentSummary | null> => {
      setBusy(true);
      try {
        const form = new FormData();
        // The same shape voice uses: Expo's fetch builds the multipart body
        // itself and its converter accepts only a string, a Blob, or an object
        // exposing `bytes()` — React Native's classic `{ uri, name, type }`
        // descriptor is none of those and throws.
        const handle = new File(file.uri);
        form.append('file', {
          name: file.name,
          type: file.type,
          bytes: () => handle.bytes(),
        } as unknown as Blob);

        const result = await api.POST('/v1/documents', {
          body: {} as never,
          bodySerializer: () => form,
        });
        if (result.error || !result.data) {
          setError(errorMessage(result.error, 'That file could not be read.'));
          return null;
        }

        const document = result.data as DocumentSummary;
        setDocuments((current) => [document, ...current]);
        return document;
      } catch {
        setError(UNREACHABLE);
        return null;
      } finally {
        setBusy(false);
      }
    },
    [],
  );

  const upload = useCallback(async (): Promise<DocumentSummary | null> => {
    setError(null);

    // The picker is Android's window, not ours. See `system-ui.ts`.
    const picked = await aroundSystemUi(
      () =>
      DocumentPicker.getDocumentAsync({
        type: ACCEPTED,
        copyToCacheDirectory: true,
      }),
      'document-picker',
    );
    if (picked.canceled || !picked.assets?.length) return null;

    const asset = picked.assets[0];
    return send({
      uri: asset.uri,
      name: asset.name || 'document.pdf',
      type: asset.mimeType || 'application/pdf',
    });
  }, [send]);

  /**
   * Photograph something and send it.
   *
   * Two steps rather than one, because the camera and the upload are
   * separate decisions: `takePhoto` returns the capture so the screen can
   * show it and offer Retake, and only `sendPhoto` spends anything.
   */
  const sendPhoto = useCallback(
    async (uri: string): Promise<DocumentSummary | null> => {
      setError(null);
      // Named, not left to the camera. The server decides what an image is
      // from the suffix — `is_image` in documents/service.py — so a capture
      // without one is handed to the text extractor, finds nothing, and
      // comes back as a file that could not be read.
      return send({ uri, name: capturedPhotoName(new Date()), type: CAPTURE_MIME });
    },
    [send],
  );

  const remove = useCallback(async (id: string) => {
    // Removed from the list first: the person asked, and waiting on a round
    // trip to reflect their own action reads as the tap not registering.
    setDocuments((current) => current.filter((document) => document.id !== id));
    try {
      await api.DELETE('/v1/documents/{document_id}', {
        params: { path: { document_id: id } },
      });
    } catch {
      // It stays gone locally; the next refresh is the correction.
    }
  }, []);

  return { documents, loading, busy, error, refresh, upload, sendPhoto, remove, setError };
}

/**
 * The questions asked of one document, and their answers.
 *
 * Kept per-document rather than globally, so opening a second document does
 * not show the first one's conversation.
 */
export function useAsking(documentId: string | null) {
  const [exchanges, setExchanges] = useState<Exchange[]>([]);
  const [asking, setAsking] = useState(false);
  const [loading, setLoading] = useState(false);

  // What was asked before, reloaded.
  //
  // `stale` matters more on a phone than it looks: opening one attachment,
  // going back and opening another is a normal gesture and leaves two
  // requests in flight. Without it the slower reply can land last and draw
  // the first document's history beneath the second document's name.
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
        // Left empty rather than shown as an error. The question box still
        // works, and a failed history read must not stand in front of it.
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

      // Rendered immediately with no answer, so the question appears the
      // moment it is asked rather than when the reply arrives. A real id
      // rather than a timestamp: two questions a millisecond apart would
      // share a key, and `settle` would then patch both with one answer.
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
        settle({ error: UNREACHABLE });
      } finally {
        setAsking(false);
      }
    },
    [documentId],
  );

  const reset = useCallback(() => setExchanges([]), []);

  return { exchanges, asking, loading, ask, reset };
}
