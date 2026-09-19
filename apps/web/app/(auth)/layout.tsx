import type { CSSProperties, ReactNode } from 'react';

import { VoiceAssembly } from '@/components/brand/voice-assembly';

/**
 * Entrance timings for the auth screens.
 *
 * The panel arrives in reading order — mark, hero, headline, copy — so the eye
 * is led rather than ambushed. The numbers are close together on purpose: the
 * whole sequence is over in well under a second, because someone arriving here
 * came to sign in, not to watch a title card.
 */
const reveal = (ms: number) => ({ '--tt-reveal-delay': `${ms}ms` }) as CSSProperties;

export default function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-dvh flex-col lg:flex-row">
      <aside className="relative flex shrink-0 flex-col justify-between overflow-hidden bg-surface-raised px-7 pb-6 pt-8 lg:w-[46%] lg:px-14 lg:py-14">
        {/* Two slow-drifting washes behind everything. They keep the panel from
            reading as a flat rectangle; they are not meant to be noticed. */}
        <div aria-hidden className="pointer-events-none absolute inset-0 overflow-hidden">
          <div className="tt-aurora absolute -left-[15%] top-[5%] size-[65%] rounded-full bg-accent/[0.07] blur-3xl" />
          <div
            className="tt-aurora absolute -right-[10%] bottom-[8%] size-[55%] rounded-full bg-presence/[0.06] blur-3xl"
            style={{ animationDelay: '-9s', animationDuration: '22s' }}
          />
        </div>

        <div className="tt-reveal-left relative flex items-center gap-2.5" style={reveal(40)}>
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

        {/* One canvas, resized by breakpoint — not one per layout. A second
            instance hidden behind `lg:hidden` would still mount and still run
            its animation loop, doing a frame's work into a box with no size.

            Small screens get the hero as a short band rather than nothing at
            all; large ones give it an aspect ratio. Either way the box is
            sized at layout time, so the canvas cannot shift anything when it
            starts drawing.

            The band is kept deliberately short. `min-h-dvh` with a `flex-1`
            main means this column already filled a phone screen exactly, so
            every pixel spent here is a pixel the form loses — and past about
            80px the page starts to scroll. */}
        <div className="relative mt-4 flex flex-col gap-8 lg:mt-0">
          <div className="tt-reveal" style={reveal(150)}>
            <VoiceAssembly className="h-14 lg:aspect-[16/9] lg:h-auto lg:max-h-[34vh]" />
          </div>
          <div className="hidden flex-col gap-4 lg:flex">
            <h2
              className="tt-reveal max-w-[16ch] text-[34px] font-bold leading-[1.1] tracking-tight text-ink text-balance"
              style={reveal(300)}
            >
              Speak, and it knows who you meant.
            </h2>
            <p
              className="tt-reveal max-w-[46ch] text-[15px] leading-relaxed text-ink-mid"
              style={reveal(400)}
            >
              Hold the microphone, say what you need in your own language, and Tok-Tok works
              out who the message is for.
            </p>
          </div>
        </div>

        <p
          className="tt-reveal relative hidden font-mono text-[11px] uppercase tracking-[0.12em] text-ink-soft lg:block"
          style={reveal(520)}
        >
          Phase 1 · identity
        </p>
      </aside>

      {/* Vertical padding scales with the viewport. The sign-up form is ~600px
          of controls that cannot shrink, so on a short screen the padding is
          the only slack available — a fixed py-12 tips the page into scrolling
          at about 700px of viewport height. Tall screens still get the full
          48px, since the clamp tops out there. */}
      <main className="flex flex-1 items-center justify-center px-6 py-[clamp(1rem,4vh,3rem)] lg:px-14">
        <div className="tt-rise w-full max-w-[26rem]">{children}</div>
      </main>
    </div>
  );
}
