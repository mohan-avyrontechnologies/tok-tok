'use client';

/**
 * Search, across everything.
 *
 * The shell for one query box that reaches chats, notes, recordings and
 * documents at once — which is the point of an assistant that remembers
 * things, and which no single section can do on its own.
 *
 * There is no cross-section search endpoint yet. Rather than wire this to
 * `/v1/conversations` and call it done, it says what it will be: a box that
 * searched only chats while sitting under a heading that says "everything"
 * would be a small lie told on every visit.
 */

import { useState } from 'react';

import { Empty, SectionPage } from '@/components/nav/section-page';

export default function SearchPage() {
  const [query, setQuery] = useState('');

  return (
    <SectionPage title="Search" subtitle="Chats, notes, recordings and documents at once.">
      <input
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder="Search everything"
        className="w-full rounded-lg border border-rule bg-surface px-4 py-3 text-sm text-ink placeholder:text-ink-soft"
      />
      <Empty
        title="Search is not wired up yet"
        hint="Each section can be read on its own today. Searching across all of them at once needs one endpoint that spans them, which is being built with the assistant."
      />
    </SectionPage>
  );
}
