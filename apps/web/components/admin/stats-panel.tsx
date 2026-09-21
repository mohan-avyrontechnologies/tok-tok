'use client';

/**
 * The numbers an administrator opens with.
 *
 * Six figures and two breakdowns — enough to answer "is anything obviously
 * wrong" at a glance, and deliberately not a reporting suite. The breakdowns
 * are rendered from whatever the server sends, so a new role or department
 * appears here without this file changing.
 */

import { useCallback, useEffect, useState } from 'react';

import { getStats, roleLabel, type AdminStats } from '@/lib/admin';

export function StatsPanel({ onPickTab }: { onPickTab: (tab: 'users' | 'groups') => void }) {
  const [stats, setStats] = useState<AdminStats | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setStats(await getStats());
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not load statistics.');
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (error) {
    return (
      <p role="alert" className="text-[13.5px] text-danger">
        {error}
      </p>
    );
  }

  if (!stats) {
    return (
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {Array.from({ length: 6 }, (_, index) => (
          <div key={index} className="h-24 animate-pulse rounded-xl border border-rule bg-surface" />
        ))}
      </div>
    );
  }

  const cards = [
    { label: 'Total users', value: stats.total_users, hint: 'Every account ever created' },
    { label: 'Active', value: stats.active_users, hint: 'Accounts that have not been switched off' },
    { label: 'Seen this week', value: stats.recently_seen, hint: 'Signed in within seven days' },
    { label: 'Administrators', value: stats.admins, hint: 'Can reach this dashboard' },
    { label: 'Groups', value: stats.total_groups, hint: 'Group conversations' },
    { label: 'Deactivated', value: stats.inactive_users, hint: 'Cannot sign in' },
  ];

  return (
    <div className="flex flex-col gap-6">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {cards.map((card) => (
          <div
            key={card.label}
            className="flex flex-col gap-1 rounded-xl border border-rule bg-surface p-4"
          >
            <span className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-soft">
              {card.label}
            </span>
            <span className="text-[28px] font-bold leading-none tabular-nums text-ink">
              {card.value}
            </span>
            <span className="text-[12.5px] text-ink-soft">{card.hint}</span>
          </div>
        ))}
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Breakdown
          title="By role"
          entries={Object.entries(stats.by_role).map(([key, count]) => [roleLabel(key), count])}
          empty="No roles assigned yet."
          onOpen={() => onPickTab('users')}
        />
        <Breakdown
          title="By department"
          entries={Object.entries(stats.by_department)}
          empty="Nobody has a department yet."
          onOpen={() => onPickTab('users')}
        />
      </div>
    </div>
  );
}

function Breakdown({
  title,
  entries,
  empty,
  onOpen,
}: {
  title: string;
  entries: [string, number][];
  empty: string;
  onOpen: () => void;
}) {
  const total = entries.reduce((sum, [, count]) => sum + count, 0);
  const sorted = [...entries].sort((a, b) => b[1] - a[1]);

  return (
    <section className="flex flex-col gap-3 rounded-xl border border-rule bg-surface p-4">
      <div className="flex items-center justify-between">
        <h2 className="text-[14px] font-semibold text-ink">{title}</h2>
        <button
          type="button"
          onClick={onOpen}
          className="text-[12.5px] text-accent-ink underline-offset-4 hover:underline"
        >
          View users
        </button>
      </div>

      {sorted.length === 0 ? (
        <p className="text-[13px] text-ink-soft">{empty}</p>
      ) : (
        <ul className="flex flex-col gap-2">
          {sorted.map(([label, count]) => (
            <li key={label} className="flex flex-col gap-1">
              <div className="flex items-baseline justify-between gap-3">
                <span className="truncate text-[13.5px] text-ink">{label}</span>
                <span className="font-mono text-[12.5px] tabular-nums text-ink-soft">{count}</span>
              </div>
              {/* A bar rather than a chart: the comparison is the only thing
                  being asked, and a bar answers it without a library. */}
              <div className="h-1.5 overflow-hidden rounded-full bg-ground" aria-hidden>
                <div
                  className="h-full rounded-full bg-accent"
                  style={{ width: `${total ? Math.max(4, (count / total) * 100) : 0}%` }}
                />
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
