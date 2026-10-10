'use client';

/**
 * "Understand this image", and what comes back.
 *
 * Sits under an attachment in the thread. Tapping the action has Tok-Tok read
 * the file; the reading then stays open with its summary, the points worth
 * keeping, and a box for follow-up questions.
 *
 * ## Why this is a button and not something that happens
 *
 * Reading a file costs a model call. A thread that analysed every attachment
 * as it scrolled past would spend one on every photograph anybody ever sent,
 * and most of them nobody wants described. So it waits to be asked, which is
 * also why somebody opening a thread where a colleague already ran it still
 * sees the action — tapping returns the stored reading immediately and for
 * nothing, because the endpoint is idempotent.
 *
 * ## Why the questions are not saved
 *
 * Nothing on the server stores a question or an answer, which is what keeps
 * one member's questions private from another in a group — there is no row to
 * leak. The history therefore belongs to `useAsking`, and closing this panel
 * forgets it. That is the honest consequence of the privacy rule rather than
 * an omission.
 */

import { useState } from 'react';

import type { components } from '@toktok/api-client';

import { Identification, Sources } from '@/components/documents/identification';
import { Button } from '@/components/ui/button';
import {
  AnalysisError,
  analyseAttachment,
  analysisAction,
  isAnswerable,
  type Analysis,
} from '@/lib/attachment-analysis';
import { useAsking } from '@/lib/asking';

type Attachment = components['schemas']['AttachmentOut'];

export function AttachmentAnalysis({ attachment }: { attachment: Attachment }) {
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [question, setQuestion] = useState('');

  const { exchanges, asking, ask } = useAsking(analysis?.id ?? null);

  const action = analysisAction(attachment.kind);
  // Voice notes have no action: their words come from transcription, which is
  // a different pipeline and not this one.
  if (action === null) return null;

  async function read() {
    setReading(true);
    setError(null);
    try {
      setAnalysis(await analyseAttachment(attachment.id));
    } catch (cause) {
      setError(
        cause instanceof AnalysisError ? cause.message : 'That file could not be read.',
      );
    } finally {
      setReading(false);
    }
  }

  if (analysis === null) {
    return (
      <div className="mt-2 flex flex-col gap-1.5">
        <button
          type="button"
          onClick={() => void read()}
          disabled={reading}
          className="self-start text-[12.5px] font-medium text-accent-ink underline-offset-2 hover:underline disabled:opacity-60"
        >
          {reading ? 'Reading…' : action}
        </button>
        {error && (
          <p role="alert" className="text-[12px] text-danger">
            {error}{' '}
            {/* Offered again rather than left as a dead end: the commonest
                cause is a request that timed out on a slow connection. */}
            <button
              type="button"
              onClick={() => void read()}
              className="font-medium underline underline-offset-2"
            >
              Try again
            </button>
          </p>
        )}
      </div>
    );
  }

  return (
    <div className="mt-2 flex flex-col gap-2 rounded-lg border border-rule-soft bg-surface p-3">
      {analysis.product && <Identification product={analysis.product} />}

      {analysis.summary ? (
        <p className="text-[13px] leading-relaxed text-ink-mid">{analysis.summary}</p>
      ) : (
        <p className="text-[13px] text-ink-soft">
          {analysis.error ?? 'Nothing could be read from this file.'}
        </p>
      )}

      {analysis.key_points.length > 0 && (
        <ul className="flex flex-col gap-1">
          {analysis.key_points.map((point) => (
            <li key={point} className="text-[12.5px] text-ink-soft">
              — {point}
            </li>
          ))}
        </ul>
      )}

      {analysis.details_partial && (
        <p className="text-[12px] text-ink-soft">
          {/* The distinction somebody acts on: an empty list here means "not
              in the part that was read", not "this file has none". */}
          This file is long — the details come from the earlier part of it.
        </p>
      )}

      {exchanges.length > 0 && (
        <div className="flex flex-col gap-3 border-t border-rule-soft pt-2">
          {exchanges.map((exchange) => (
            <div key={exchange.id} className="flex flex-col gap-1">
              <p className="text-[12.5px] font-semibold text-ink">{exchange.question}</p>
              {exchange.error ? (
                <p className="text-[12.5px] text-danger">{exchange.error}</p>
              ) : exchange.answer === null ? (
                <p className="text-[12.5px] text-ink-soft">Reading…</p>
              ) : exchange.answer.found ? (
                <>
                  <p className="text-[12.5px] text-ink-mid">{exchange.answer.answer}</p>
                  {exchange.answer.grounded && <Sources sources={exchange.answer.sources} />}
                  {exchange.answer.quotes.map((quote, index) => (
                    <p
                      key={index}
                      className="border-l-2 border-accent pl-2.5 text-[11.5px] text-ink-soft"
                    >
                      “{quote}”
                    </p>
                  ))}
                </>
              ) : exchange.answer.asked_back ? (
                // We could not tell what the product is, so one question is
                // asked instead of a guess being priced.
                <p className="text-[12.5px] text-ink">{exchange.answer.asked_back}</p>
              ) : (
                // The model's own refusal, kept rather than smoothed over: a
                // confident answer drawn from nothing would be worse.
                <p className="text-[12.5px] text-ink-soft">This file does not say.</p>
              )}
            </div>
          ))}
        </div>
      )}

      {isAnswerable(analysis) && (
        <div className="flex items-end gap-2 border-t border-rule-soft pt-2">
          <input
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              // Enter asks, the same contract the composer has.
              if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault();
                void ask(question);
                setQuestion('');
              }
            }}
            placeholder="Ask about this file"
            aria-label="Ask about this file"
            className="h-8 min-w-0 flex-1 rounded-md border border-rule bg-ground px-2.5 text-[12.5px] text-ink placeholder:text-ink-soft/70"
          />
          <Button
            variant="secondary"
            onClick={() => {
              void ask(question);
              setQuestion('');
            }}
            disabled={asking || !question.trim()}
            className="h-8 shrink-0 px-2.5 text-[12px]"
          >
            {asking ? 'Reading' : 'Ask'}
          </Button>
        </div>
      )}
    </div>
  );
}
