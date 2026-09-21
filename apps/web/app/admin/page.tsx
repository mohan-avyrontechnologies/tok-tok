'use client';

/**
 * The admin dashboard.
 *
 * Three views behind one header — the numbers, the people, the groups —
 * because an administrator moves between them constantly and a page load
 * between each would be friction for no gain.
 *
 * The route guard here is presentation, not protection. Every request this
 * page makes is authorised again on the server, so a determined visitor who
 * edits their way past the redirect finds a dashboard whose every panel
 * returns 404. That is the intended outcome: the UI is a convenience over a
 * backend that does not trust it.
 */

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useCallback, useEffect, useState } from 'react';

import { GroupsPanel } from '@/components/admin/groups-panel';
import { StatsPanel } from '@/components/admin/stats-panel';
import { UsersPanel } from '@/components/admin/users-panel';
import { isAdmin, useAuth, useRequireAuth } from '@/lib/auth';

type Tab = 'overview' | 'users' | 'groups';

const TABS: { id: Tab; label: string }[] = [
  { id: 'overview', label: 'Overview' },
  { id: 'users', label: 'Users' },
  { id: 'groups', label: 'Groups' },
];

export default function AdminPage() {
  const { status } = useRequireAuth();
  const { user } = useAuth();
  const router = useRouter();
  const [tab, setTab] = useState<Tab>('overview');

  const admin = isAdmin(user);

  useEffect(() => {
    // Only once the session is known: redirecting while `user` is still null
    // would bounce an administrator out of their own dashboard on reload.
    if (status === 'authenticated' && !admin) router.replace('/chat');
  }, [status, admin, router]);

  const onLeave = useCallback(() => router.push('/chat'), [router]);

  if (status === 'loading' || (status === 'authenticated' && !admin)) {
    return (
      <div className="flex min-h-dvh items-center justify-center" aria-busy="true">
        <div
          aria-hidden
          className="size-6 animate-spin rounded-full border-2 border-rule border-t-accent"
        />
      </div>
    );
  }

  return (
    <div className="flex min-h-dvh flex-col bg-ground">
      <header className="border-b border-rule bg-surface">
        <div className="mx-auto flex w-full max-w-[72rem] flex-col gap-4 px-4 pb-0 pt-4 sm:px-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-col gap-0.5">
              <h1 className="text-[20px] font-bold tracking-tight text-ink">Administration</h1>
              <p className="text-[13.5px] text-ink-soft">
                People, roles and groups. Conversations stay private.
              </p>
            </div>
            <div className="flex items-center gap-3">
              <span className="hidden text-[13px] text-ink-soft sm:inline">
                {user?.display_name}
              </span>
              <button
                type="button"
                onClick={onLeave}
                className="rounded-full border border-rule px-3 py-1.5 text-[13px] text-ink-mid transition-colors hover:border-accent hover:text-ink"
              >
                Back to chat
              </button>
            </div>
          </div>

          <nav className="-mb-px flex gap-1" aria-label="Admin sections">
            {TABS.map((entry) => {
              const active = tab === entry.id;
              return (
                <button
                  key={entry.id}
                  type="button"
                  onClick={() => setTab(entry.id)}
                  aria-current={active ? 'page' : undefined}
                  className={`rounded-t-lg border-b-2 px-4 py-2.5 text-[14px] font-medium transition-colors ${
                    active
                      ? 'border-accent text-ink'
                      : 'border-transparent text-ink-soft hover:text-ink'
                  }`}
                >
                  {entry.label}
                </button>
              );
            })}
          </nav>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[72rem] flex-1 px-4 py-6 sm:px-6">
        {tab === 'overview' && <StatsPanel onPickTab={setTab} />}
        {tab === 'users' && <UsersPanel currentUserId={user?.id ?? ''} />}
        {tab === 'groups' && <GroupsPanel />}
      </main>

      <footer className="border-t border-rule bg-surface px-4 py-3 sm:px-6">
        <p className="mx-auto w-full max-w-[72rem] text-[12.5px] text-ink-soft">
          Administration covers accounts, roles and group membership. It does not grant access to
          private conversations.{' '}
          <Link href="/chat" className="text-accent-ink underline-offset-4 hover:underline">
            Back to Tok-Tok
          </Link>
        </p>
      </footer>
    </div>
  );
}
