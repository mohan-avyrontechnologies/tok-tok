'use client';

/**
 * Documents, on the web.
 *
 * Android has had this for a while and the browser had nothing, which is
 * exactly the asymmetry the brief forbids — the endpoints were already
 * there, only the page was missing.
 *
 * Two states in one route: the list, and one document with the questions
 * asked of it. Opening a document is state rather than a route for the same
 * reason as on the phone — going back to the list is the common move.
 *
 * Answers print the sentences they came from, and "this document does not
 * say" is shown as a plain statement rather than an error. Most documents
 * do not answer most questions, and a system that treats that as a failure
 * teaches people to distrust the answers it *does* give.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import { Empty, SectionPage } from '@/components/nav/section-page';
import { Identification, Sources } from '@/components/documents/identification';
import { PhotoCaptureButton } from '@/components/documents/photo-capture';
import { Button } from '@/components/ui/button';
import type { components } from '@toktok/api-client';

import { api, errorMessage } from '@/lib/api';
import { useAsking } from '@/lib/asking';

// From the generated client rather than written out here. The hand-written
// copies of these drifted the moment the server grew a field — `product`
// existed on the API and on the wire and simply was not visible to this
// page, which is the quiet half of a duplicated type.
type DocumentDetail = components['schemas']['DocumentDetail'];
type Document = components['schemas']['DocumentOut'];

/** What each kind is called on screen. Nouns, not codes. */
const KIND_LABEL: Record<DocumentDetail['kind'], string> = {
  person: 'Person',
  organisation: 'Organisation',
  date: 'Date',
  amount: 'Amount',
  identifier: 'Reference',
  contact: 'Contact',
  other: 'Detail',
};

// `Answer` and `Exchange` live in `lib/asking` now, shared with the thread's
// attachment panel. Two copies were two places for one bug, and this one had
// it: the exchange id was `Date.now()`, so two questions a millisecond apart
// shared a key and whichever answer arrived first patched both.



/**
 * What the server will read.
 *
 * Images included: one is read by a vision model into prose and then
 * chunked and answered exactly like a document, so a screenshot can be
 * asked what its error message says.
 */
// Everything `extract_text` can read. Extensions as well as media types,
// because Windows reports a .md file as `text/plain` and some browsers
// report a .docx as `application/zip` — matching on either is what makes
// the dialog show the file somebody is looking at.
const ACCEPTED =
  '.pdf,.txt,.md,.csv,.docx,.xlsx,.pptx,.png,.jpg,.jpeg,.gif,.webp,' +
  'application/pdf,text/plain,text/markdown,text/csv,image/*';

export default function DocumentsPage() {
  const [documents, setDocuments] = useState<Document[]>([]);
  const [open, setOpen] = useState<Document | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [question, setQuestion] = useState('');

  // The question history belongs to the hook, and so does its clearing:
  // nothing on the server stores a question or an answer, which is what
  // keeps them private per person.
  const { exchanges, asking, ask, reset } = useAsking(open?.id ?? null);
  const picker = useRef<HTMLInputElement>(null);

  const refresh = useCallback(async () => {
    const { data } = await api.GET('/v1/documents');
    if (data) setDocuments(data.documents as Document[]);
    setLoading(false);
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const upload = useCallback(
    async (file: File) => {
      setBusy(true);
      setError(null);
      try {
        // Multipart straight to the API: documents are read on arrival and
        // the original is never stored, so there is nothing to put in a
        // bucket and no presigned ticket to ask for.
        const form = new FormData();
        form.append('file', file);
        const result = await api.POST('/v1/documents', {
          body: {} as never,
          bodySerializer: () => form,
        });
        if (result.error || !result.data) {
          setError(errorMessage(result.error, 'That file could not be read.'));
          return;
        }
        setDocuments((current) => [result.data as Document, ...current]);
      } finally {
        setBusy(false);
      }
    },
    [],
  );


  const remove = useCallback(async (id: string) => {
    setDocuments((current) => current.filter((document) => document.id !== id));
    await api.DELETE('/v1/documents/{document_id}', { params: { path: { document_id: id } } });
  }, []);

  // --- one document ---------------------------------------------------------
  if (open) {
    const answerable = open.status === 'ready';
    return (
      <SectionPage title={open.filename}>
        <button
          type="button"
          onClick={() => {
            setOpen(null);
            reset();
          }}
          className="-mt-4 self-start text-sm text-accent hover:underline"
        >
          ‹ All documents
        </button>

        {/* Above the summary: what the thing *is* comes before what the
            picture of it looks like. */}
        {open.product && <Identification product={open.product} />}
        {open.summary && <p className="text-sm text-ink-mid">{open.summary}</p>}
        <p className="text-xs text-ink-soft">
          {[open.page_count && `${open.page_count} pages`, `${open.chunk_count} passages indexed`]
            .filter(Boolean)
            .join(' · ')}
        </p>

        {open.key_points.length > 0 && (
          <section className="flex flex-col gap-2">
            <h2 className="text-xs uppercase tracking-wide text-ink-soft">What matters</h2>
            <ul className="flex flex-col gap-1.5">
              {open.key_points.map((point) => (
                <li key={point} className="flex gap-2 text-sm text-ink-mid">
                  <span aria-hidden className="text-ink-soft">
                    •
                  </span>
                  <span>{point}</span>
                </li>
              ))}
            </ul>
          </section>
        )}

        {open.details.length > 0 && (
          <section className="flex flex-col gap-2">
            <h2 className="text-xs uppercase tracking-wide text-ink-soft">Details</h2>
            <dl className="divide-y divide-rule rounded-lg border border-rule">
              {open.details.map((detail) => (
                <div
                  key={`${detail.label}:${detail.value}`}
                  className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-4 py-2.5"
                >
                  <dt className="min-w-40 text-sm text-ink-soft">
                    {detail.label}
                    <span className="ml-2 text-xs text-ink-soft/70">
                      {KIND_LABEL[detail.kind]}
                    </span>
                  </dt>
                  {/* Monospaced and selectable: these get retyped into forms,
                      and a proportional font makes 1 and l the same glyph. */}
                  <dd className="flex-1 select-all font-mono text-sm text-ink">{detail.value}</dd>
                </div>
              ))}
            </dl>
          </section>
        )}

        {/* Said only when it is true, and said plainly. Without it an empty
            Details list means "this document states none" while sometimes
            meaning "we stopped reading before we reached them". */}
        {open.details_partial && (
          <p className="text-xs text-ink-soft">
            This document is long — details were read from the earlier part of it.
            Ask a question below to search the whole of it.
          </p>
        )}

        {!answerable && (
          <p className="rounded-lg bg-danger-wash px-4 py-3 text-sm text-danger">
            {open.error ?? 'This document is still being read.'}
          </p>
        )}

        <div className="flex flex-col gap-5">
          {exchanges.map((exchange) => (
            <div key={exchange.id} className="flex flex-col gap-2">
              <p className="text-sm font-semibold text-ink">{exchange.question}</p>
              {exchange.error ? (
                <p className="text-sm text-danger">{exchange.error}</p>
              ) : exchange.answer === null ? (
                <p className="text-sm text-ink-soft">Reading…</p>
              ) : exchange.answer.found ? (
                <div className="flex flex-col gap-2">
                  <p className="text-sm text-ink-mid">{exchange.answer.answer}</p>
                  {exchange.answer.grounded && <Sources sources={exchange.answer.sources} />}
                  {exchange.answer.quotes.map((quote, index) => (
                    <p
                      key={index}
                      className="border-l-2 border-accent pl-3 text-xs text-ink-soft"
                    >
                      “{quote}”
                    </p>
                  ))}
                </div>
              ) : exchange.answer.asked_back ? (
                // Asked back rather than answered. Not a failure and not
                // styled as one: we could not tell which product it is, and
                // one question settles it. Guessing and then pricing the
                // guess is the output this exists to avoid.
                <p className="text-sm text-ink">{exchange.answer.asked_back}</p>
              ) : (
                <p className="text-sm text-ink-soft">This document does not say.</p>
              )}
            </div>
          ))}
        </div>

        {answerable && (
          <div className="flex flex-col gap-2">
            <textarea
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              placeholder="Ask this document something"
              rows={3}
              className="w-full rounded-lg border border-rule bg-surface p-3 text-sm text-ink placeholder:text-ink-soft"
            />
            <Button
              onClick={() => {
                void ask(question);
                setQuestion('');
              }}
              disabled={asking || !question.trim()}
            >
              {asking ? 'Reading…' : 'Ask'}
            </Button>
          </div>
        )}
      </SectionPage>
    );
  }

  // --- the list -------------------------------------------------------------
  return (
    <SectionPage
      title="Documents"
      subtitle="Upload a file and ask it questions. Answers come from the document itself."
      action={
        <div className="flex items-start gap-2">
          <input
            ref={picker}
            type="file"
            accept={ACCEPTED}
            className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) void upload(file);
              event.target.value = '';
            }}
          />
          <Button onClick={() => picker.current?.click()} disabled={busy}>
            {busy ? 'Reading the file…' : 'Upload a document'}
          </Button>
          {/* A photograph goes through the same `upload` as a picked file —
              it is a JPEG with a name, and the server reads it with the same
              vision pass it already uses for a screenshot. */}
          <PhotoCaptureButton onUse={upload} disabled={busy} busy={busy} />
        </div>
      }
    >
      {error && <p className="text-sm text-danger">{error}</p>}

      {loading ? (
        <p className="text-sm text-ink-soft">Loading…</p>
      ) : documents.length === 0 ? (
        <Empty
          title="Nothing to read yet"
          hint="Upload a PDF, text or Markdown file and ask it questions. Answers come from the document itself, with the words they came from."
        />
      ) : (
        <ul className="flex flex-col gap-2">
          {documents.map((document) => (
            <li key={document.id}>
              <div className="flex items-center gap-3 rounded-xl border border-rule bg-surface p-4">
                <button
                  type="button"
                  onClick={() => {
                    setOpen(document);
                    reset();
                    setQuestion('');
                  }}
                  className="flex min-w-0 flex-1 flex-col items-start gap-1 text-left"
                >
                  <span className="truncate text-sm font-semibold text-ink">
                    {document.filename}
                  </span>
                  <span className="line-clamp-2 text-xs text-ink-soft">
                    {document.status === 'ready'
                      ? (document.summary ?? `${document.chunk_count} passages indexed`)
                      : (document.error ?? 'Still being read…')}
                  </span>
                </button>
                <button
                  type="button"
                  onClick={() => void remove(document.id)}
                  className="shrink-0 text-xs text-ink-soft hover:text-danger"
                >
                  Delete
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </SectionPage>
  );
}
