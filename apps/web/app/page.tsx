'use client';

import { useQuery } from '@tanstack/react-query';
import { SERVER_EVENTS, CLIENT_EVENTS } from '@toktok/contracts';

import { api } from '@/lib/api';

/**
 * P0 status page.
 *
 * This is scaffolding, not product: it exists to prove the seam works
 * end to end — the generated client calls the FastAPI backend, the socket
 * contract imports cleanly, and the design tokens paint both themes. The
 * chat interface replaces it in P2.
 */
export default function StatusPage() {
  const health = useQuery({
    queryKey: ['health'],
    queryFn: async () => {
      const { data, error } = await api.GET('/ready');
      // A 503 still returns a body listing which dependency is down, which is
      // more useful here than a thrown error.
      if (error) return error as never;
      return data;
    },
    refetchInterval: 10_000,
  });

  return (
    <main className="mx-auto flex min-h-dvh max-w-3xl flex-col gap-10 px-6 py-16">
      <header className="flex flex-col gap-3">
        <p className="font-mono text-[11px] uppercase tracking-[0.14em] text-accent-ink">
          Phase 0 · foundation
        </p>
        <h1 className="text-4xl font-bold tracking-tight text-ink">Tok-Tok</h1>
        <p className="max-w-prose text-lg text-ink-mid">
          Speak, and it knows who you meant. The chat interface arrives in P2 — this page
          confirms the backend, the generated client and the design tokens are wired together.
        </p>
      </header>

      <section className="flex flex-col gap-3">
        <h2 className="font-mono text-[11px] uppercase tracking-[0.14em] text-ink-soft">
          Backend readiness
        </h2>

        {health.isPending && (
          <div className="flex flex-col gap-2" aria-busy="true">
            {[0, 1, 2].map((i) => (
              <div key={i} className="h-12 animate-pulse rounded-lg bg-surface-raised" />
            ))}
          </div>
        )}

        {health.isError && (
          <div className="rounded-lg border border-danger bg-danger-wash px-4 py-3 text-sm text-danger">
            Cannot reach the API at {process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000'}.
            Start it with <code className="font-mono">npm run api:dev</code>.
          </div>
        )}

        {health.data && (
          <ul className="flex flex-col gap-2">
            {health.data.checks.map((check) => (
              <li
                key={check.name}
                className="flex items-center justify-between rounded-lg border border-rule bg-surface px-4 py-3"
              >
                <span className="font-mono text-sm text-ink">{check.name}</span>
                <span className="flex items-center gap-2 text-sm">
                  <span
                    aria-hidden
                    className="size-2 rounded-full"
                    style={{
                      background: check.ok
                        ? 'var(--tt-color-success)'
                        : 'var(--tt-color-danger)',
                    }}
                  />
                  <span className={check.ok ? 'text-success' : 'text-danger'}>
                    {check.ok ? 'ready' : (check.detail ?? 'unavailable')}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="flex flex-col gap-3">
        <h2 className="font-mono text-[11px] uppercase tracking-[0.14em] text-ink-soft">
          Socket contract — generated from the Python models
        </h2>
        <div className="grid gap-2 sm:grid-cols-2">
          {[
            { label: 'server → client', events: SERVER_EVENTS },
            { label: 'client → server', events: CLIENT_EVENTS },
          ].map((group) => (
            <div
              key={group.label}
              className="flex flex-col gap-2 rounded-lg border border-rule bg-surface p-4"
            >
              <p className="font-mono text-[11px] text-ink-soft">{group.label}</p>
              <ul className="flex flex-wrap gap-1.5">
                {group.events.map((event) => (
                  <li
                    key={event}
                    className="rounded border border-rule-soft bg-surface-raised px-2 py-0.5 font-mono text-[11px] text-ink"
                  >
                    {event}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </section>
    </main>
  );
}
