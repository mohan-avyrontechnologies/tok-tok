/**
 * The places a person can be, named once.
 *
 * Both the desktop rail and the mobile bar read this, so they cannot drift
 * into disagreeing about what exists or what it is called. Android has its
 * own copy in `apps/mobile/app/(app)/_layout.tsx` — deliberately, because a
 * shared constant across two runtimes would force a package for four rows,
 * and the thing that actually has to match is the *vocabulary*, which is
 * short enough to read side by side.
 *
 * Order is the order they appear, and it is not alphabetical: it runs from
 * the thing opened many times a day to the thing opened occasionally.
 */

export interface Section {
  /** Route prefix. `/chats` matches `/chats/01ABC` too. */
  readonly href: string;
  /** What it is called, everywhere, on both platforms. */
  readonly label: string;
  /** Mirrors the glyph set in the Android tab bar. */
  readonly glyph: 'chats' | 'notes' | 'recordings' | 'documents';
}

export const SECTIONS: readonly Section[] = [
  { href: '/chats', label: 'Chats', glyph: 'chats' },
  { href: '/notes', label: 'Notes', glyph: 'notes' },
  { href: '/recordings', label: 'Recordings', glyph: 'recordings' },
  { href: '/documents', label: 'Documents', glyph: 'documents' },
] as const;

/**
 * Reached from the rail's footer rather than being sections of their own.
 *
 * A section is a place you live; these are things you do and then leave. On
 * Android the same distinction puts search in the header and settings inside
 * the profile tab.
 */
export const UTILITIES = [
  { href: '/search', label: 'Search' },
  { href: '/notifications', label: 'Notifications' },
  { href: '/settings', label: 'Settings' },
] as const;

/** True when `pathname` is inside `href` — `/chats/01ABC` is still Chats. */
export function isCurrent(pathname: string, href: string): boolean {
  return pathname === href || pathname.startsWith(`${href}/`);
}
