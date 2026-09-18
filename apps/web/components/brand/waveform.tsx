'use client';

/**
 * The ambient waveform on the auth screens.
 *
 * Not decoration for its own sake: the microphone is this product's primary
 * control, and the sign-in screen is where someone forms their first idea of
 * what Tok-Tok is. Bars are seeded deterministically rather than randomly so
 * server and client render the same markup — a random height here would be a
 * hydration mismatch.
 *
 * The real recording waveform in P4 is driven by an AnalyserNode. This one is
 * decorative and says so to assistive technology.
 */

const BAR_COUNT = 44;

// A fixed pseudo-random sequence: smooth enough to read as speech, varied
// enough not to look like a pattern.
function barHeight(index: number): number {
  const wave =
    Math.sin(index * 0.55) * 0.5 + Math.sin(index * 1.7 + 1.2) * 0.3 + Math.sin(index * 0.23) * 0.2;
  return round(14 + Math.abs(wave) * 76);
}

/**
 * Fixed precision, because React serialises a full-precision float into the
 * server HTML and the browser reports a rounded one — which React reports as
 * a hydration mismatch even though the computation is identical on both
 * sides. Rounding here makes the two strings agree.
 */
function round(value: number): number {
  return Math.round(value * 1000) / 1000;
}

export function Waveform({ className = '' }: { className?: string }) {
  return (
    <div
      aria-hidden
      className={`flex h-24 items-center gap-[3px] ${className}`}
      style={{ contain: 'layout paint' }}
    >
      {Array.from({ length: BAR_COUNT }, (_, index) => (
        <span
          key={index}
          className="tt-bar w-[3px] rounded-full bg-accent"
          style={{
            height: `${barHeight(index)}%`,
            // Opacity falls off toward the edges so the bank reads as a
            // fragment of something continuous rather than a closed shape.
            opacity: round(0.25 + 0.6 * Math.sin((index / (BAR_COUNT - 1)) * Math.PI)),
            animationDelay: `${(index % 11) * 110}ms`,
            animationDuration: `${1800 + (index % 5) * 260}ms`,
          }}
        />
      ))}
    </div>
  );
}
