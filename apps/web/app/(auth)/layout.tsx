import type { ReactNode } from 'react';

import { Waveform } from '@/components/brand/waveform';

/**
 * Split layout: the product's idea on the left, the form on the right.
 *
 * On narrow screens the brand panel collapses to a compact header rather
 * than disappearing — someone signing up on a phone should still see what
 * they are signing up for.
 */
export default function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-dvh flex-col lg:flex-row">
      <aside className="relative flex shrink-0 flex-col justify-between overflow-hidden bg-surface-raised px-7 py-8 lg:w-[46%] lg:px-14 lg:py-14">
        <div className="flex items-center gap-2.5">
          <span
            aria-hidden
            className="flex size-8 items-center justify-center rounded-lg bg-accent text-white"
          >
            <svg viewBox="0 0 24 24" className="size-4" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M12 3v10" strokeLinecap="round" />
              <path d="M8 6v4M16 6v4M4 9v2M20 9v2" strokeLinecap="round" opacity="0.65" />
              <path d="M7 16a5 5 0 0 0 10 0M12 19v2" strokeLinecap="round" />
            </svg>
          </span>
          <span className="text-lg font-bold tracking-tight text-ink">Tok-Tok</span>
        </div>

        <div className="hidden flex-col gap-8 lg:flex">
          <Waveform />
          <div className="flex flex-col gap-4">
            <h2 className="max-w-[16ch] text-[34px] font-bold leading-[1.1] tracking-tight text-ink text-balance">
              Speak, and it knows who you meant.
            </h2>
            <p className="max-w-[46ch] text-[15px] leading-relaxed text-ink-mid">
              Hold the microphone, say what you need in your own language, and Tok-Tok works
              out who the message is for.
            </p>
          </div>
        </div>

        <p className="hidden font-mono text-[11px] uppercase tracking-[0.12em] text-ink-soft lg:block">
          Phase 1 · identity
        </p>
      </aside>

      <main className="flex flex-1 items-center justify-center px-6 py-12 lg:px-14">
        <div className="tt-rise w-full max-w-[26rem]">{children}</div>
      </main>
    </div>
  );
}
