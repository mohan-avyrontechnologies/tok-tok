/**
 * The four section marks.
 *
 * Drawn rather than imported from an icon set, for one reason: they have to
 * read as the same family as the Android tab bar, which draws its own from
 * primitives because React Native has no SVG by default. Two icon libraries
 * would guarantee two visual languages.
 *
 * All four sit on a 20×20 box with the same 2px stroke, so they share weight
 * at a glance even though their shapes differ.
 */

import type { Section } from './sections';

export function Glyph({ glyph, className = '' }: { glyph: Section['glyph']; className?: string }) {
  const common = {
    width: 20,
    height: 20,
    viewBox: '0 0 20 20',
    fill: 'none',
    stroke: 'currentColor',
    strokeWidth: 2,
    strokeLinecap: 'round' as const,
    strokeLinejoin: 'round' as const,
    className,
    'aria-hidden': true,
  };

  switch (glyph) {
    // The product's own mark, so the place people spend most of their time
    // is the one carrying the brand.
    case 'chats':
      return (
        <svg {...common}>
          <path d="M3 8v4M7 5v10M11 7v6M15 4v12" />
        </svg>
      );
    // A clock, for things that come due.
    case 'notes':
      return (
        <svg {...common}>
          <circle cx="10" cy="10" r="7" />
          <path d="M10 6v4l2.5 2" />
        </svg>
      );
    // A record dot inside a ring — the universal shape for capture.
    case 'recordings':
      return (
        <svg {...common}>
          <circle cx="10" cy="10" r="7" />
          <circle cx="10" cy="10" r="3" fill="currentColor" stroke="none" />
        </svg>
      );
    // A page with a line of text on it. Squarer than the two circles, which
    // is what separates it at small sizes.
    case 'documents':
      return (
        <svg {...common}>
          <path d="M5 3h7l3 3v11H5z" />
          <path d="M8 11h4" />
        </svg>
      );
  }
}
