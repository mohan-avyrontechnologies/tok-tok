'use client';

/**
 * The signed-in shell.
 *
 * A route group, so none of these paths gain a segment: this file wraps
 * `/chats`, `/notes`, `/recordings` and the rest without appearing in any
 * URL. The rail is rendered once here rather than per page, which is what
 * stops it flickering between sections.
 *
 * Authentication is checked once, in the same place. A page inside this
 * group can assume there is a user; the alternative — every page calling
 * `useRequireAuth` for itself — is one forgotten call away from a screen
 * that renders somebody else's empty state to a signed-out visitor.
 */

import { Announcer } from '@/components/announcer';
import { AppRail } from '@/components/nav/app-rail';
import { useRequireAuth } from '@/lib/auth';

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const { status } = useRequireAuth();

  // `useRequireAuth` redirects on 'anonymous'; until it resolves there is
  // nothing honest to draw. Deliberately blank rather than a spinner: the
  // session is read from a cookie and resolves in a frame or two, and a
  // spinner that flashes for 30ms reads as jank.
  if (status !== 'authenticated') return <div className="min-h-dvh bg-ground" />;

  return (
    <div className="min-h-dvh bg-ground">
      {/* Draws nothing: it listens for the spoken announcement, which is
          addressed to the person rather than to whichever page is open. */}
      <Announcer />
      <AppRail />
      {/* Room for the rail: bottom on a phone, left from tablet up. */}
      <main className="min-h-dvh pb-20 md:pb-0 md:pl-20">{children}</main>
    </div>
  );
}
