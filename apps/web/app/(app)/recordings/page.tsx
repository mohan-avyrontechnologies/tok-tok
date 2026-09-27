'use client';

/**
 * Meetings and calls, in one place.
 *
 * One section rather than two, because they are one object: audio, then a
 * transcript, then a summary, then the things somebody agreed to do. Only
 * where the audio came from differs, and a filter says that better than a
 * second near-identical screen that drifts out of step with the first.
 *
 * Nothing records yet — there is no capture, no backend model, no endpoint.
 * This is the shell, and it says so plainly rather than showing controls
 * that do nothing. A disabled button with no explanation is worse than an
 * empty room with a sign in it.
 */

import { useState } from 'react';

import { Empty, SectionPage } from '@/components/nav/section-page';

const FILTERS = ['All', 'Meetings', 'Calls'] as const;
type Filter = (typeof FILTERS)[number];

export default function RecordingsPage() {
  const [filter, setFilter] = useState<Filter>('All');

  return (
    <SectionPage
      title="Recordings"
      subtitle="Meetings and calls, with transcripts and what was agreed."
    >
      <div className="flex gap-2" role="tablist" aria-label="Filter recordings">
        {FILTERS.map((option) => (
          <button
            key={option}
            type="button"
            role="tab"
            aria-selected={filter === option}
            onClick={() => setFilter(option)}
            className={[
              'rounded-full border px-4 py-1.5 text-sm transition-colors',
              filter === option
                ? 'border-accent bg-accent-wash font-medium text-accent'
                : 'border-rule text-ink-soft hover:text-ink-mid',
            ].join(' ')}
          >
            {option}
          </button>
        ))}
      </div>

      {filter === 'Calls' ? (
        // Said here rather than discovered later. Recording a phone call is
        // restricted on Android and effectively unavailable on iOS, and the
        // honest thing is to say so before somebody plans around it.
        <Empty
          title="Call recording is not available yet"
          hint="Recording a phone call is restricted by Android and not permitted at all on iOS. The transcript and follow-up parts are being built first, and will work for any audio we are allowed to capture."
        />
      ) : (
        <Empty
          title="No recordings yet"
          hint="Meeting recordings will appear here with their transcript, a summary, the important points and any action items — in the language you choose."
        />
      )}
    </SectionPage>
  );
}
