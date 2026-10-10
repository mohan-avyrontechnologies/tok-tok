'use client';

/**
 * What the photograph was identified as, and how much of it to believe.
 *
 * The design problem here is that an identification is two different kinds
 * of claim wearing one sentence. "Tata Nexon, post-2023 facelift" is a badge
 * that was read and a headlamp shape that was interpreted, and somebody
 * deciding whether to act on it needs to see the seam. So the cues and the
 * inferences are listed separately and labelled, rather than being folded
 * into prose that reads uniformly confident.
 *
 * The headline already carries its own hedging — "exact variant not
 * determinable from a front view" — because it is written by the model that
 * made the identification and knows what it could not see. It is shown as
 * written rather than reformatted.
 */

import { useState } from 'react';

import type { components } from '@toktok/api-client';

type Product = components['schemas']['ProductOut'];

/** Low is not a weaker shade of high; it changes what the app will do. */
const CONFIDENCE: Record<string, { label: string; className: string }> = {
  high: { label: 'Confident', className: 'bg-accent/10 text-accent-ink' },
  medium: { label: 'Fairly sure', className: 'bg-surface-raised text-ink-mid' },
  low: { label: 'Not sure', className: 'bg-danger-wash text-danger' },
};

export function Identification({ product }: { product: Product }) {
  // Collapsed by default. The headline is the answer; the cues are the
  // working, and somebody who trusts the answer should not have to scroll
  // past the reasoning to reach the question box.
  const [showWorking, setShowWorking] = useState(false);

  const confidence = CONFIDENCE[product.confidence] ?? CONFIDENCE.low!;
  const hasWorking = product.visible_cues.length > 0 || product.inferred.length > 0;

  return (
    <section className="flex flex-col gap-2 rounded-xl border border-rule bg-surface p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-[15px] font-semibold text-ink">{product.headline}</h3>
        <span className={`rounded-full px-2 py-0.5 text-[11.5px] font-medium ${confidence.className}`}>
          {confidence.label}
        </span>
      </div>

      {product.clarifying_question && (
        // Only ever set when confidence is low, and then it is the whole
        // interaction: nothing is answered about a product we cannot name,
        // because a sourced, dated price for the wrong car is the worst
        // thing this feature can produce.
        <p className="rounded-lg border border-danger/40 bg-danger-wash px-3 py-2 text-[13.5px] text-ink">
          {product.clarifying_question}
        </p>
      )}

      {hasWorking && (
        <>
          <button
            type="button"
            onClick={() => setShowWorking((value) => !value)}
            aria-expanded={showWorking}
            className="self-start text-[12.5px] text-ink-soft underline-offset-4 hover:text-ink hover:underline"
          >
            {showWorking ? 'Hide how this was identified' : 'How was this identified?'}
          </button>

          {showWorking && (
            <dl className="flex flex-col gap-2 text-[13px]">
              {product.visible_cues.length > 0 && (
                <div>
                  <dt className="font-medium text-ink">Visible in the photo</dt>
                  <dd>
                    <ul className="list-disc pl-5 text-ink-mid">
                      {product.visible_cues.map((cue) => (
                        <li key={cue}>{cue}</li>
                      ))}
                    </ul>
                  </dd>
                </div>
              )}
              {product.inferred.length > 0 && (
                <div>
                  <dt className="font-medium text-ink">Worked out from it</dt>
                  <dd>
                    <ul className="list-disc pl-5 text-ink-mid">
                      {product.inferred.map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </dd>
                </div>
              )}
            </dl>
          )}
        </>
      )}
    </section>
  );
}

/**
 * The sources under a looked-up answer.
 *
 * Shown rather than tucked away, because the claim being made is "this is
 * true today" and the only thing supporting that is where it came from. An
 * answer whose sources are hidden is asking to be trusted on the strength
 * of its formatting.
 */
export function Sources({ sources }: { sources: components['schemas']['Source'][] }) {
  if (sources.length === 0) return null;
  return (
    <div className="flex flex-col gap-1 border-l-2 border-accent/40 pl-3">
      <p className="text-[11.5px] font-medium uppercase tracking-wide text-ink-soft">
        Looked up just now
      </p>
      <ul className="flex flex-col gap-0.5">
        {sources.map((source) => (
          <li key={source.uri}>
            <a
              href={source.uri}
              target="_blank"
              // `noreferrer` as well as `noopener`: these are search results,
              // which is to say links we did not choose.
              rel="noopener noreferrer"
              className="text-[12.5px] text-accent-ink underline-offset-4 hover:underline"
            >
              {source.title}
            </a>
          </li>
        ))}
      </ul>
    </div>
  );
}
