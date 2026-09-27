/**
 * The frame every section sits in.
 *
 * Shared so the four sections cannot drift apart in the small ways that make
 * an application feel assembled rather than designed — a heading two pixels
 * lower here, a different gap there. What varies between sections is the
 * content; the chrome is decided once.
 */

import type { ReactNode } from 'react';

export function SectionPage({
  title,
  subtitle,
  action,
  children,
}: {
  title: string;
  /** One line, for a section whose purpose is not obvious from its name. */
  subtitle?: string;
  /** The section's primary verb, top right. */
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="mx-auto flex min-h-dvh w-full max-w-5xl flex-col gap-6 px-5 py-8 md:px-8">
      <header className="flex items-start justify-between gap-4">
        <div className="flex flex-col gap-1">
          <h1 className="text-2xl font-bold text-ink">{title}</h1>
          {subtitle && <p className="text-sm text-ink-soft">{subtitle}</p>}
        </div>
        {action}
      </header>
      {children}
    </div>
  );
}

/**
 * What a section shows before it has anything in it.
 *
 * Emptiness is a state worth designing: it is the first thing every new
 * person sees, and "nothing here" with no explanation reads as broken
 * rather than new. `hint` says what would put something here.
 */
export function Empty({
  title,
  hint,
  action,
}: {
  title: string;
  hint: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-rule px-6 py-16 text-center">
      <p className="text-base font-semibold text-ink">{title}</p>
      <p className="max-w-sm text-sm text-ink-soft">{hint}</p>
      {action}
    </div>
  );
}
