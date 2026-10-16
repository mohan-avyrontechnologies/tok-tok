"use client";

/**
 * The four views, on the web.
 *
 * This replaces the *list* inside the reminder panel and nothing else. The
 * create flow above it — type or speak, confirm, save — is untouched and
 * still writes reminders, because Phase 2 is a read change: the obligation
 * engine has been recording state beside the old path for a while, and this
 * is the first screen that shows it.
 *
 * Rows come from two tables and the reader is not told which. An obligation
 * and a reminder you set yourself both answer "what have I agreed to", and
 * the server has already merged and sorted them — see `ObligationViewsResponse`
 * for why that merge is not done here.
 *
 * What differs by source is only what can be *done* to a row. An obligation
 * can be completed by either party, cancelled, snoozed; a reminder of your
 * own is completed or cancelled through the reminders API it came from. The
 * row works out which from `source` rather than the caller having to.
 */

import { useCallback, useEffect, useState } from "react";
import type { components } from "@toktok/api-client";

import { api } from "@/lib/api";
import { VIEWS, type ViewKey } from "@/lib/obligation-views";

type Item = components["schemas"]["ViewItem"];
type Views = components["schemas"]["ObligationViewsResponse"];

// `suggested` is in the response and not yet drawn here. Confirming a task
// is a phone decision — it happens in the minutes after a recording, with the
// phone already in hand — so the web client carries the key and ignores it
// rather than offering a half of the flow. The mobile section is
// `apps/mobile/components/obligations/suggestions.tsx`; this is the file to
// mirror it into when the web side gets its turn.
const EMPTY: Views = { suggested: [], today: [], mine: [], theirs: [], done: [] };

/** The zone the browser is actually in, which the server must not guess. */
function browserZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Kolkata";
  } catch {
    return "Asia/Kolkata";
  }
}

/**
 * A deadline, as a person reads it.
 *
 * Relative inside a day because "in 20 minutes" is what decides whether you
 * act now, absolute beyond it because "in 4 days" is not something anybody
 * plans against. Undated says so rather than showing an empty cell — an
 * obligation with no deadline is usually one nobody has answered yet, which
 * is a fact about it and not a missing value.
 */
export function deadlineLabel(iso: string | null | undefined): string {
  if (!iso) return "No date";
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return "No date";

  const minutes = Math.round((at.getTime() - Date.now()) / 60000);
  const absolute = at.toLocaleString(undefined, {
    weekday: "short",
    hour: "numeric",
    minute: "2-digit",
  });

  if (minutes < -60 * 24 || minutes > 60 * 24) return absolute;
  if (minutes < -60) return `${Math.round(-minutes / 60)}h ago`;
  if (minutes < -1) return `${-minutes} min ago`;
  if (minutes <= 1) return "Now";
  if (minutes < 60) return `in ${minutes} min`;
  return `in ${Math.round(minutes / 60)}h`;
}

/**
 * How the row describes the other person.
 *
 * Named from the reader's side, because "Bhavana" alone does not say whether
 * she is waiting on you or you on her — and that is the single most useful
 * thing on the row.
 */
export function partyLabel(item: Item): string | null {
  if (!item.other_party_name) return null;
  return item.role === "mine"
    ? `${item.other_party_name} asked`
    : `waiting on ${item.other_party_name}`;
}

export function ObligationList({
  /** Bumped by the panel after it saves, to pull the new row in. */
  version = 0,
  onError,
}: {
  version?: number;
  onError?: (message: string | null) => void;
}) {
  const [views, setViews] = useState<Views>(EMPTY);
  const [view, setView] = useState<ViewKey>("today");
  const [loading, setLoading] = useState(true);

  const zone = browserZone();

  const refresh = useCallback(async () => {
    const { data, error: failed } = await api.GET("/v1/obligations/views", {
      params: { query: { timezone: zone } },
    });
    if (failed) {
      onError?.("Could not load what you have agreed to.");
      setLoading(false);
      return;
    }
    setViews((data ?? EMPTY) as Views);
    setLoading(false);
  }, [zone, onError]);

  useEffect(() => {
    void refresh();
  }, [refresh, version]);

  async function act(item: Item, action: "complete" | "cancel" | "snooze") {
    onError?.(null);

    if (item.source === "reminder") {
      // Still the reminders API: this row came from that table and the old
      // path is still the one that owns it. Snooze is not offered on these,
      // so only two actions can arrive here.
      const target = { params: { path: { reminder_id: item.id } } };
      if (action === "cancel") await api.DELETE("/v1/reminders/{reminder_id}", target);
      else await api.POST("/v1/reminders/{reminder_id}/complete", target);
    } else {
      const target = { params: { path: { obligation_id: item.id } } };
      if (action === "complete") {
        await api.POST("/v1/obligations/{obligation_id}/complete", target);
      } else if (action === "cancel") {
        await api.POST("/v1/obligations/{obligation_id}/cancel", target);
      } else {
        await api.POST("/v1/obligations/{obligation_id}/snooze", {
          ...target,
          body: { minutes: 10 },
        });
      }
    }
    await refresh();
  }

  const current = VIEWS.find((option) => option.key === view) ?? VIEWS[0];
  const items = views[view] ?? [];

  return (
    <div className="flex flex-col gap-4 border-t border-rule pt-4">
      {/* Four, so they fit without scrolling — which is most of the point of
          there being four. The selected chip is the heading. */}
      <div className="flex gap-2">
        {VIEWS.map((option) => {
          const selected = option.key === view;
          const count = (views[option.key] ?? []).length;
          return (
            <button
              key={option.key}
              type="button"
              onClick={() => setView(option.key)}
              aria-pressed={selected}
              className={[
                "flex shrink-0 items-center gap-2 rounded-full border px-3 py-1.5 text-xs transition-colors",
                selected
                  ? "border-accent bg-accent-wash font-medium text-accent"
                  : "border-rule text-ink-soft hover:text-ink-mid",
              ].join(" ")}
            >
              {option.label}
              {/* Only when there is something to count. A row of zeroes is
                  noise, and the number that matters is lost in it. */}
              {count > 0 && <span className="font-semibold">{count}</span>}
            </button>
          );
        })}
      </div>

      <section className="flex flex-col gap-2">
        <h3 className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-soft">
          {current.label}
        </h3>
        {loading ? (
          <p className="text-[13px] text-ink-soft">…</p>
        ) : items.length === 0 ? (
          <p className="text-[13px] text-ink-soft">{current.empty}</p>
        ) : (
          items.map((item) => (
            <ObligationRow
              key={`${item.source}:${item.id}`}
              item={item}
              onAct={(action) => void act(item, action)}
            />
          ))
        )}
      </section>
    </div>
  );
}

function ObligationRow({
  item,
  onAct,
}: {
  item: Item;
  onAct: (action: "complete" | "cancel" | "snooze") => void;
}) {
  const party = partyLabel(item);
  // Terminal rows are history. Offering "Done" on something already done is
  // a button that cannot do anything, and Done is the view where most of
  // these live.
  const finished = item.state === "completed" || item.state === "cancelled";
  const [open, setOpen] = useState(false);

  return (
    <div className="flex flex-col rounded-lg border border-rule">
      <div className="flex items-start justify-between gap-3 px-3 py-2">
        <div className="flex min-w-0 flex-col gap-0.5">
          {item.source === "obligation" ? (
            // Only an obligation has anything to open: a reminder has no
            // assigner, no evidence and no event log, so a disclosure arrow
            // on one would promise something that is not there.
            <button
              type="button"
              onClick={() => setOpen((shown) => !shown)}
              aria-expanded={open}
              className="truncate text-left text-[14px] font-medium text-ink hover:text-accent"
            >
              {item.title}
            </button>
          ) : (
            <span className="truncate text-[14px] font-medium text-ink">{item.title}</span>
          )}
          <span className="text-[12px] text-ink-soft">
            {/* State as a word, not a colour alone — a colour is unreadable
                to anybody who cannot see it and ambiguous to everybody
                else. */}
            {item.state_label}
            {` · ${deadlineLabel(item.deadline_at)}`}
            {party ? ` · ${party}` : ""}
          </span>
        </div>
        {!finished && (
          <div className="flex shrink-0 items-center gap-1">
            <RowAction label="Done" onClick={() => onAct("complete")} />
            {item.source === "obligation" && (
              <RowAction label="Snooze" onClick={() => onAct("snooze")} />
            )}
            <RowAction label="Cancel" onClick={() => onAct("cancel")} />
          </div>
        )}
      </div>
      {open && <ObligationDetail id={item.id} />}
    </div>
  );
}

/**
 * Why this row exists, and everything that has happened to it.
 *
 * "Why am I being reminded about this" has to be answerable, and the answer
 * is the sentence the model quoted plus every move since. Fetched on open
 * rather than with the list, because a list of fifty rows does not want
 * fifty event logs attached to it.
 */
function ObligationDetail({ id }: { id: string }) {
  const [detail, setDetail] = useState<
    components["schemas"]["ObligationOut"] | null
  >(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    void (async () => {
      const { data, error } = await api.GET("/v1/obligations/{obligation_id}", {
        params: { path: { obligation_id: id } },
      });
      if (!alive) return;
      if (error) setFailed(true);
      else setDetail(data ?? null);
    })();
    return () => {
      alive = false;
    };
  }, [id]);

  if (failed) {
    return (
      <p className="border-t border-rule px-3 py-2 text-[12px] text-ink-soft">
        Could not load the history.
      </p>
    );
  }
  if (!detail) {
    return <p className="border-t border-rule px-3 py-2 text-[12px] text-ink-soft">…</p>;
  }

  return (
    <div className="flex flex-col gap-2 border-t border-rule px-3 py-2">
      {detail.evidence && (
        <figure className="flex flex-col gap-1">
          <figcaption className="font-mono text-[10px] uppercase tracking-[0.12em] text-ink-soft">
            What was said
          </figcaption>
          {/* The quote, verbatim. A model that cannot point at the sentence
              did not find one, which is why the extraction schema requires
              this and why it is the first thing shown here. */}
          <blockquote className="border-l-2 border-rule pl-2 text-[12.5px] italic text-ink-mid">
            {detail.evidence}
          </blockquote>
        </figure>
      )}
      {detail.assigner_name && (
        <p className="text-[12px] text-ink-soft">
          {detail.assigner_name} asked {detail.owner_name ?? "them"}
          {detail.deadline_text ? ` · ${detail.deadline_text}` : ""}
        </p>
      )}
      <ol className="flex flex-col gap-0.5">
        {detail.events.map((event, index) => (
          <li key={`${event.event}:${event.created_at}:${index}`} className="text-[12px] text-ink-soft">
            {event.event}
            {" · "}
            {new Date(event.created_at).toLocaleString(undefined, {
              month: "short",
              day: "numeric",
              hour: "numeric",
              minute: "2-digit",
            })}
            {/* Who moved it. A state the model changed and a state a person
                changed are different kinds of fact. */}
            {` · ${event.actor}`}
          </li>
        ))}
      </ol>
    </div>
  );
}

function RowAction({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="rounded-full border border-rule px-2 py-0.5 text-[11.5px] text-ink-soft transition-colors hover:border-accent hover:text-ink"
    >
      {label}
    </button>
  );
}
