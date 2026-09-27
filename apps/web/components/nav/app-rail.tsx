'use client';

/**
 * The navigation that is always there.
 *
 * One component, two shapes, because they are the same navigation and a
 * second component would be a second thing to keep in step:
 *
 *   ≥768px   a vertical rail down the left, sections then utilities
 *   <768px   a horizontal bar across the bottom, sections only
 *
 * The utilities drop below 768px rather than being crammed in. On a phone-
 * width browser they live where Android puts them — search in the header,
 * settings behind the avatar — so the two platforms agree about what is a
 * place and what is an errand.
 */

import Link from 'next/link';
import { usePathname } from 'next/navigation';

import { useAuth } from '@/lib/auth';

import { Glyph } from './glyph';
import { isCurrent, SECTIONS, UTILITIES } from './sections';

export function AppRail() {
  const pathname = usePathname();
  const { user } = useAuth();

  return (
    <nav
      aria-label="Sections"
      className={[
        // Bottom bar on a phone, left rail from tablet up.
        'fixed inset-x-0 bottom-0 z-30 flex items-center justify-around',
        'border-t border-rule bg-surface',
        // `pb-[env(safe-area-inset-bottom)]`: iOS home indicator, same
        // reasoning as the Android inset that the tab bar already handles.
        'pb-[env(safe-area-inset-bottom)]',
        'md:inset-y-0 md:left-0 md:right-auto md:w-20 md:flex-col md:justify-start',
        'md:gap-1 md:border-r md:border-t-0 md:pb-0 md:pt-4',
      ].join(' ')}
    >
      <Link
        href="/chats"
        className="hidden md:mb-4 md:flex md:size-10 md:items-center md:justify-center"
        aria-label="Tok-Tok"
      >
        <span className="text-lg font-bold text-accent">◆</span>
      </Link>

      {SECTIONS.map((section) => {
        const current = isCurrent(pathname, section.href);
        return (
          <Link
            key={section.href}
            href={section.href}
            aria-current={current ? 'page' : undefined}
            className={[
              'flex flex-1 flex-col items-center justify-center gap-1 py-2',
              'md:min-h-16 md:flex-none md:self-stretch',
              'text-[11px] transition-colors',
              current ? 'text-accent' : 'text-ink-soft hover:text-ink-mid',
            ].join(' ')}
          >
            <Glyph glyph={section.glyph} />
            <span className={current ? 'font-semibold' : undefined}>{section.label}</span>
          </Link>
        );
      })}

      {/* Utilities: rail only. See the note at the top. */}
      <div className="hidden md:mt-auto md:flex md:w-full md:flex-col md:items-center md:gap-1 md:pb-4">
        {UTILITIES.map((utility) => (
          <Link
            key={utility.href}
            href={utility.href}
            title={utility.label}
            aria-label={utility.label}
            className={[
              'flex size-10 items-center justify-center rounded-lg text-sm transition-colors',
              isCurrent(pathname, utility.href)
                ? 'bg-accent-wash text-accent'
                : 'text-ink-soft hover:bg-surface-raised hover:text-ink-mid',
            ].join(' ')}
          >
            {utility.label === 'Search' ? '⌕' : utility.label === 'Notifications' ? '◔' : '⚙'}
          </Link>
        ))}
        <Link
          href="/profile"
          title={user?.display_name ?? 'Profile'}
          className={[
            'mt-1 flex size-10 items-center justify-center rounded-full text-xs font-semibold',
            isCurrent(pathname, '/profile')
              ? 'bg-accent text-white'
              : 'bg-surface-raised text-ink-mid hover:text-ink',
          ].join(' ')}
        >
          {(user?.display_name ?? '?').slice(0, 1).toUpperCase()}
        </Link>
      </div>
    </nav>
  );
}
