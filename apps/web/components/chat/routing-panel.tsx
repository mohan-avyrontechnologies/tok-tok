'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import type { components } from '@toktok/api-client';

import { Button } from '@/components/ui/button';
import { api, errorMessage } from '@/lib/api';

type Routing = components['schemas']['RoutingOut'];
type Target = components['schemas']['RoutingTargetOut'];
type RoutingCandidate = components['schemas']['RoutingCandidateOut'];

/**
 * Where the routing decision becomes visible.
 *
 * The rule this interface exists to serve: **nothing is delivered to someone
 * the speaker did not clearly name.** So the recipients are shown *before*
 * anything is sent, each with the confidence behind it, and a name the
 * resolver could not settle is a tappable question rather than a guess.
 *
 * When every name did resolve, the message sends on its own — and a countdown
 * offers it back. Speaking should feel fast; it should not feel irreversible.
 */
export function RoutingPanel({
  initialTranscript,
  onClose,
  onDelivered,
}: {
  initialTranscript?: string;
  onClose: () => void;
  onDelivered: () => void;
}) {
  const [transcript, setTranscript] = useState(initialTranscript ?? '');
  const [routing, setRouting] = useState<Routing | null>(null);
  const [chosen, setChosen] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [undoLeft, setUndoLeft] = useState(0);
  const [sentRoutingId, setSentRoutingId] = useState<string | null>(null);
  const countdown = useRef<ReturnType<typeof setInterval> | null>(null);

  const stopCountdown = useCallback(() => {
    if (countdown.current) clearInterval(countdown.current);
    countdown.current = null;
  }, []);

  useEffect(() => stopCountdown, [stopCountdown]);

  async function analyse() {
    const text = transcript.trim();
    if (!text) return;

    setBusy(true);
    setError(null);
    const result = await api.POST('/v1/ai/route', { body: { transcript: text } });
    setBusy(false);

    if (result.error || !result.data) {
      setError(errorMessage(result.error, 'Could not work out who that was for.'));
      return;
    }

    const next = result.data as Routing;
    setRouting(next);
    // Pre-select the leading candidate for each name so an ambiguous result
    // is one tap from correct rather than a blank form.
    setChosen(
      Object.fromEntries(
        next.targets
          .filter((t) => t.candidates.length > 0)
          .map((t) => [t.spoken, t.candidates[0]!.target_id]),
      ),
    );

    if (!next.requires_confirmation) await send(next);
  }

  async function send(current: Routing) {
    setBusy(true);
    setError(null);
    const result = await api.POST('/v1/ai/routings/{routing_id}/send', {
      params: { path: { routing_id: current.id } },
    });
    setBusy(false);

    if (result.error || !result.data) {
      setError(errorMessage(result.error, 'That message did not send.'));
      return;
    }

    onDelivered();
    setSentRoutingId(current.id);
    // The undo window. Long enough to notice, short enough that the recipient
    // has probably not replied yet.
    setUndoLeft(result.data.undo_seconds);
    stopCountdown();
    countdown.current = setInterval(() => {
      setUndoLeft((left) => {
        if (left <= 1) {
          stopCountdown();
          onClose();
          return 0;
        }
        return left - 1;
      });
    }, 1000);
  }

  async function confirm() {
    if (!routing) return;
    const targetIds = routing.targets
      .map((t) => chosen[t.spoken])
      .filter((value): value is string => Boolean(value));

    if (targetIds.length === 0) {
      setError('Choose who this is for.');
      return;
    }

    setBusy(true);
    setError(null);
    const result = await api.POST('/v1/ai/routings/{routing_id}/confirm', {
      params: { path: { routing_id: routing.id } },
      body: { target_ids: targetIds, message_body: routing.message_body || transcript },
    });
    setBusy(false);

    if (result.error || !result.data) {
      setError(errorMessage(result.error, 'That message did not send.'));
      return;
    }
    onDelivered();
    onClose();
  }

  async function undo() {
    if (!sentRoutingId) return;
    stopCountdown();
    setBusy(true);
    await api.POST('/v1/ai/routings/{routing_id}/undo', {
      params: { path: { routing_id: sentRoutingId } },
    });
    setBusy(false);
    onDelivered();
    onClose();
  }

  // --- sent, counting down -------------------------------------------------
  if (sentRoutingId && undoLeft > 0) {
    return (
      <Shell onClose={onClose} title="Sent">
        <div className="flex items-center justify-between gap-4 rounded-lg border border-accent bg-accent-wash px-4 py-3">
          <p className="text-[14px] text-ink">
            Delivered to{' '}
            <strong>
              {routing?.targets
                .map((t) => t.candidates.find((c) => c.target_id === chosen[t.spoken])?.display_name)
                .filter(Boolean)
                .join(', ')}
            </strong>
          </p>
          <button
            type="button"
            onClick={() => void undo()}
            disabled={busy}
            className="shrink-0 font-semibold text-accent-ink underline-offset-4 hover:underline"
          >
            Undo ({undoLeft})
          </button>
        </div>
      </Shell>
    );
  }

  return (
    <Shell onClose={onClose} title="Send by voice">
      <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
        What you said
        <textarea
          value={transcript}
          onChange={(event) => setTranscript(event.target.value)}
          rows={3}
          placeholder="Standup moved to ten. Send this to Abhilash and Uday."
          aria-label="Transcript"
          className="resize-none rounded-lg border border-rule bg-ground px-3 py-2 text-[14px] font-normal text-ink placeholder:text-ink-soft/70 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
        />
        <span className="text-[12px] font-normal text-ink-soft">
          Correct it if it was misheard — the message sends in your words, not ours.
        </span>
      </label>

      {!routing && (
        <Button onClick={() => void analyse()} loading={busy} disabled={!transcript.trim()}>
          Work out who this is for
        </Button>
      )}

      {routing && (
        <>
          {routing.message_body && (
            <div className="flex flex-col gap-1 rounded-lg border border-rule bg-ground px-3 py-2">
              <span className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-soft">
                The message
              </span>
              <p className="text-[14px] text-ink">{routing.message_body}</p>
            </div>
          )}

          {routing.targets.length === 0 && (
            <p className="rounded-lg border border-rule bg-ground px-3 py-2 text-[13.5px] text-ink-soft">
              No recipient was named. Say who it is for — &ldquo;send this to
              Abhilash&rdquo; — or close this and type the message instead.
            </p>
          )}

          <div className="flex flex-col gap-3">
            {routing.targets.map((target) => (
              <TargetRow
                key={target.spoken}
                target={target}
                chosenId={chosen[target.spoken]}
                onChoose={(id) => setChosen((c) => ({ ...c, [target.spoken]: id }))}
              />
            ))}
          </div>

          {routing.targets.length > 0 && (
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={onClose}>
                Cancel
              </Button>
              <Button onClick={() => void confirm()} loading={busy}>
                Send
              </Button>
            </div>
          )}
        </>
      )}

      {error && (
        <p role="alert" className="text-[13px] text-danger">
          {error}
        </p>
      )}
    </Shell>
  );
}

/**
 * One name the speaker said.
 *
 * A confident match is a settled chip. An ambiguous one is a row of choices,
 * because the honest thing to show when two people match equally well is
 * both of them.
 */
function TargetRow({
  target,
  chosenId,
  onChoose,
}: {
  target: Target;
  chosenId?: string;
  onChoose: (id: string) => void;
}) {
  const settled = target.decision === 'confident';

  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-baseline gap-2">
        <span className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-soft">
          heard
        </span>
        <span className="text-[13.5px] font-semibold text-ink">“{target.spoken}”</span>
        {!settled && (
          <span className="text-[12px] text-accent-ink">{target.reason}</span>
        )}
      </div>

      {target.candidates.length === 0 ? (
        <p className="text-[13px] text-danger">Nobody in your contacts matches that name.</p>
      ) : (
        <div className="flex flex-wrap gap-1.5">
          {target.candidates.map((candidate) => (
            <Chip
              key={candidate.target_id}
              candidate={candidate}
              selected={candidate.target_id === chosenId}
              settled={settled}
              onSelect={() => onChoose(candidate.target_id)}
            />
          ))}
        </div>
      )}
    </div>
  );
}

function Chip({
  candidate,
  selected,
  settled,
  onSelect,
}: {
  candidate: RoutingCandidate;
  selected: boolean;
  settled: boolean;
  onSelect: () => void;
}) {
  const percent = Math.round(candidate.confidence * 100);
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      // The confidence is shown, not hidden. Someone deciding whether to
      // trust a suggestion deserves to know how sure it actually is.
      title={Object.entries(candidate.signals)
        .map(([name, value]) => `${name} ${value}`)
        .join(' · ')}
      className={[
        'flex items-center gap-2 rounded-full border px-3 py-1.5 text-[13px] transition-colors',
        selected
          ? 'border-accent bg-accent-wash text-ink'
          : 'border-rule bg-surface text-ink-mid hover:border-accent',
      ].join(' ')}
    >
      {candidate.target_type === 'group' && (
        <svg viewBox="0 0 24 24" className="size-3.5" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
          <circle cx="9" cy="8" r="3" />
          <path d="M3 20a6 6 0 0 1 12 0M16 11a3 3 0 1 0 0-6M18 20a6 6 0 0 0-3-5.2" strokeLinecap="round" />
        </svg>
      )}
      <span className="font-medium">{candidate.display_name}</span>
      <span
        className={`font-mono text-[10.5px] tabular-nums ${settled ? 'text-success' : 'text-ink-soft'}`}
      >
        {percent}%
      </span>
    </button>
  );
}

function Shell({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: React.ReactNode;
}) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="tt-rise flex w-full max-w-[30rem] flex-col gap-4 rounded-xl border border-rule bg-surface p-6 shadow-lg"
      >
        <div className="flex items-center justify-between">
          <h2 className="text-[18px] font-bold tracking-tight text-ink">{title}</h2>
          <button
            type="button"
            onClick={onClose}
            className="text-[13px] text-ink-soft hover:text-ink"
          >
            Close
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
