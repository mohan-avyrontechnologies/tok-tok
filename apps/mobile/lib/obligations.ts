/**
 * Obligations, from the phone's side.
 *
 * Built on the same principle as `lib/reminders.ts`: every decision is the
 * backend's. This fetches the four views already split and sorted, relays
 * the five ways a person can overrule the model, and holds no state machine
 * of its own — there is one of those, in `core/obligations.py`, and a second
 * copy here would drift from it within a release.
 *
 * No alarm scheduling, unlike the reminder flow. Obligations do not ring yet:
 * delivery is a later phase, and `obligations_notify` is off on the server.
 * Scheduling a local alarm for one would be this phone inventing a
 * notification policy the product has not agreed on.
 */
import { useCallback, useEffect, useState } from 'react';

import type { components } from '@toktok/api-client';

import { api } from './api';
import { syncFences } from './location/place-fences';
import type { ViewKey } from './obligation-views';

export type ViewItem = components['schemas']['ViewItem'];
export type ObligationDetail = components['schemas']['ObligationOut'];

export type ObligationAction =
  | 'complete'
  | 'cancel'
  | 'snooze'
  | 'confirm'
  | 'dismiss'
  /**
   * No, I did not ask for that.
   *
   * Distinct from `dismiss`, which is the answer to a suggestion, and from
   * `cancel`, which is work called off. This one reverses something the
   * product did on its own — and it is what makes acting without asking
   * acceptable, so it has to be one tap with no dialog.
   *
   * Offered only while `item.undoable`, which the server decides. The client
   * does not work that out from the state: two apps computing it is two
   * chances to show a button that 422s.
   */
  | 'undo'
  /**
   * Off the list for good.
   *
   * Distinct from `cancel`, which is a state and stays visible under Done.
   * Somebody who called a task off usually wants to see that they did;
   * deleting is the other thing, and Done is where most of it happens.
   */
  | 'delete';

/**
 * What the server said, when it refused.
 *
 * `openapi-fetch` does not throw on a 4xx or 5xx — it returns `{ data, error }`
 * and leaves the choice to the caller. Every other call site in this app
 * destructures and checks it; these did not, and the cost was precise: a
 * confirm that 500ed looked exactly like a confirm that did nothing. No
 * throw, so no catch, so the refresh ran, so the row came back unchanged and
 * the card sat there with no message.
 *
 * Prefers the server's own sentence, because the API writes those for people.
 */
function serverSaid(error: unknown, fallback: string): string {
  const body = error as { message?: unknown; code?: unknown } | null;
  if (typeof body?.message === 'string' && body.message.trim()) return body.message;
  if (typeof body?.code === 'string') return `${fallback} (${body.code})`;
  return fallback;
}

type Views = Record<ViewKey, ViewItem[]>;

const EMPTY: Views = { suggested: [], today: [], mine: [], theirs: [], done: [] };

/** The phone's own zone. The server must not guess this. */
function deviceZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Kolkata';
  } catch {
    return 'Asia/Kolkata';
  }
}

export interface ObligationFlow {
  views: Views;
  loading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
  act: (item: ViewItem, action: ObligationAction) => Promise<void>;
  /**
   * Confirm a suggestion, with the corrections in the same request.
   *
   * Separate from `act` because it carries a body, and because the one
   * correction the card offers — the importance — is the one a person has to
   * be able to fix *before* agreeing. A wrong `medical` caught here costs a
   * tap; caught at three in the morning it costs the feature.
   */
  /**
   * Confirm a suggestion, with the corrections in the same request.
   *
   * Returns the reason it failed, or null. Returned *as well as* being set on
   * the flow, because a list of four suggestions has one error slot and four
   * cards: the screen-level message cannot say which card it is about, and
   * the card that was tapped is the only place the message belongs.
   */
  /** Clear the Done view. Returns how many went, or null on failure. */
  clearDone: () => Promise<number | null>;
  /** Change when a confirmed task reminds you. See the implementation. */
  retrigger: (
    item: ViewItem,
    fields: { trigger: string; place_id: string | null },
  ) => Promise<string | null>;
  confirmTask: (
    item: ViewItem,
    fields?: { importance?: string; trigger?: string; place_id?: string | null },
  ) => Promise<string | null>;
  detail: (id: string) => Promise<ObligationDetail | null>;
}

export function useObligations(): ObligationFlow {
  const [views, setViews] = useState<Views>(EMPTY);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const zone = deviceZone();

  const refresh = useCallback(async () => {
    try {
      const result = await api.GET('/v1/obligations/views', {
        params: { query: { timezone: zone } },
      });
      if (result.error || !result.data) {
        setError('Could not load what you have agreed to.');
        setLoading(false);
        return;
      }
      // Spread over the empty shape rather than cast onto it. A server one
      // version behind — mid-deploy, or a phone talking to a stale instance
      // — sends four keys, and `flow.views.suggested` would then be
      // undefined on a screen that iterates it.
      setViews({ ...EMPTY, ...(result.data as Partial<Views>) });
      setError(null);
    } catch {
      setError('Could not reach Tok-Tok. Check your connection.');
    }
    setLoading(false);
  }, [zone]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const act = useCallback(
    async (item: ViewItem, action: ObligationAction) => {
      setError(null);
      try {
        if (item.source === 'reminder') {
          // A reminder somebody set themselves is never a suggestion, so
          // these two cannot reach the branch below. Refused rather than
          // mapped onto something: silently completing a reminder because a
          // confirm button was wired to the wrong row would be worse.
          if (action === 'confirm' || action === 'dismiss' || action === 'undo') return;

          // Still the reminders API: this row came from that table and the
          // old path still owns it. Snooze is not offered on these rows, so
          // only two actions can arrive here.
          const target = { params: { path: { reminder_id: item.id } } };
          const { error } =
            action === 'delete'
              ? // `POST .../delete`, not `DELETE .../{id}` — that one already
                // exists on reminders and means *cancel*. See the note on the
                // endpoint.
                await api.POST('/v1/reminders/{reminder_id}/delete', target)
              : action === 'cancel'
                ? await api.DELETE('/v1/reminders/{reminder_id}', target)
                : await api.POST('/v1/reminders/{reminder_id}/complete', target);
          if (error) {
            setError(serverSaid(error, 'That could not be saved.'));
            return;
          }
        } else {
          const target = { params: { path: { obligation_id: item.id } } };
          const { error } =
            action === 'confirm'
              ? // No body on this path. Confirming *with* corrections is
                // `confirmTask`, which the suggestion card uses; this is the
                // bare confirmation the list offers.
                await api.POST('/v1/obligations/{obligation_id}/confirm', {
                  ...target,
                  body: {},
                })
              : action === 'delete'
                ? await api.POST('/v1/obligations/{obligation_id}/delete', target)
                : action === 'dismiss'
                  ? await api.POST('/v1/obligations/{obligation_id}/dismiss', target)
                  : action === 'undo'
                    ? await api.POST('/v1/obligations/{obligation_id}/undo', target)
                  : action === 'complete'
                    ? await api.POST('/v1/obligations/{obligation_id}/complete', target)
                    : action === 'cancel'
                      ? await api.POST('/v1/obligations/{obligation_id}/cancel', target)
                      : await api.POST('/v1/obligations/{obligation_id}/snooze', {
                          ...target,
                          body: { minutes: 10 },
                        });
          if (error) {
            // eslint-disable-next-line no-console
            console.warn(`[tasks] ${action} refused: ${JSON.stringify(error)}`);
            setError(serverSaid(error, 'That could not be saved.'));
            return;
          }
        }
      } catch {
        setError('Could not reach Tok-Tok. Check your connection.');
        return;
      }
      await refresh();
    },
    [refresh],
  );

  const confirmTask = useCallback(
    async (
      item: ViewItem,
      fields: { importance?: string; trigger?: string; place_id?: string | null } = {},
    ) => {
      // A reminder set by hand is never a suggestion, so it can never be
      // confirmed. Refused rather than mapped onto something else.
      if (item.source === 'reminder') return 'A reminder you set yourself is already yours.';
      setError(null);
      try {
        const { error } = await api.POST('/v1/obligations/{obligation_id}/confirm', {
          params: { path: { obligation_id: item.id } },
          body: fields,
        });
        if (error) {
          // eslint-disable-next-line no-console
          console.warn(`[tasks] confirm refused: ${JSON.stringify(error)}`);
          const why = serverSaid(error, 'That could not be confirmed.');
          setError(why);
          return why;
        }
      } catch {
        const why = 'Could not reach Tok-Tok. Check your connection.';
        setError(why);
        return why;
      }
      await refresh();
      // A confirmation is one of the three moments the set of fences can
      // change — the others are launch and coming back to the foreground.
      // Syncing here rather than on a timer means a task confirmed at the
      // kitchen table is already being watched for before the phone leaves.
      void syncFences();
      return null;
    },
    [refresh],
  );

  /**
   * Change when a confirmed task reminds you.
   *
   * The same `PATCH` the suggestion card's corrections go through, reachable
   * from a row that is already live. It exists because the alternative was
   * unrecoverable: a task confirmed with no trigger could never become a
   * place reminder, and the only way back was to cancel it and record the
   * conversation again.
   *
   * Returns the reason it failed, or null, like `confirmTask` — and for the
   * same reason: a list has one error slot and many rows.
   */
  const retrigger = useCallback(
    async (
      item: ViewItem,
      fields: { trigger: string; place_id: string | null },
    ): Promise<string | null> => {
      if (item.source === 'reminder') {
        return 'A reminder you set yourself cannot be tied to a place yet.';
      }
      setError(null);
      try {
        const { error } = await api.PATCH('/v1/obligations/{obligation_id}', {
          params: { path: { obligation_id: item.id } },
          body: fields,
        });
        if (error) {
          // eslint-disable-next-line no-console
          console.warn(`[tasks] retrigger refused: ${JSON.stringify(error)}`);
          const why = serverSaid(error, 'That could not be changed.');
          setError(why);
          return why;
        }
      } catch {
        const why = 'Could not reach Tok-Tok. Check your connection.';
        setError(why);
        return why;
      }
      await refresh();
      // The set of fences has almost certainly just changed — that is the
      // whole point of this call.
      void syncFences();
      return null;
    },
    [refresh],
  );

  /**
   * One obligation with its event log, fetched when a row is opened.
   *
   * Not part of the list: fifty rows do not want fifty event logs attached
   * to them, and nobody opens more than one or two.
   */
  const detail = useCallback(async (id: string): Promise<ObligationDetail | null> => {
    try {
      const result = await api.GET('/v1/obligations/{obligation_id}', {
        params: { path: { obligation_id: id } },
      });
      if (result.error || !result.data) return null;
      return result.data;
    } catch {
      return null;
    }
  }, []);

  /**
   * Delete every finished task and reminder the Done view is showing.
   *
   * Returns how many went, or null when it failed. A count rather than
   * nothing, so the screen can say "12 cleared" instead of leaving somebody
   * to infer it from a list that emptied — and zero is a real answer worth
   * saying, because an already-empty view is different from a button that
   * did not work.
   */
  const clearDone = useCallback(async (): Promise<number | null> => {
    setError(null);
    try {
      const { data, error } = await api.POST('/v1/obligations/clear-done', {
        params: { query: { timezone: deviceZone() } },
      });
      if (error || !data) {
        // eslint-disable-next-line no-console
        console.warn(`[tasks] clear-done refused: ${JSON.stringify(error)}`);
        setError(serverSaid(error, 'Those could not be cleared.'));
        return null;
      }
      await refresh();
      return data.cleared;
    } catch {
      setError('Could not reach Tok-Tok. Check your connection.');
      return null;
    }
  }, [refresh]);

  return {
    views,
    loading,
    error,
    refresh,
    act,
    confirmTask,
    retrigger,
    clearDone,
    detail,
  };
}

/**
 * Whether this account is on the obligation views yet.
 *
 * `null` while unknown, which callers must treat as "draw neither" rather
 * than "off". Defaulting to off would render the old screen for a frame and
 * then replace it, and a screen that rearranges itself after load reads as a
 * bug rather than as a rollout.
 */
export function useObligationsUi(): boolean | null {
  const [enabled, setEnabled] = useState<boolean | null>(null);

  useEffect(() => {
    let alive = true;
    void (async () => {
      try {
        const result = await api.GET('/v1/users/me');
        // A failed request leaves the old screen in place. Falling back to
        // what already worked is the safe way to be wrong here.
        if (alive) setEnabled(Boolean(result.data?.obligations_ui));
      } catch {
        if (alive) setEnabled(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  return enabled;
}

/**
 * A deadline, as a person reads it.
 *
 * Relative inside a day because "in 20 minutes" is what decides whether you
 * act now, absolute beyond it because "in 4 days" is not something anybody
 * plans against. Undated says so rather than showing a blank — an obligation
 * with no deadline is usually one nobody has answered yet, which is a fact
 * about it and not a missing value.
 */
export function deadlineLabel(iso: string | null | undefined): string {
  if (!iso) return 'No date';
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return 'No date';

  const minutes = Math.round((at.getTime() - Date.now()) / 60000);
  if (minutes < -60 * 24 || minutes > 60 * 24) {
    return at.toLocaleString(undefined, {
      weekday: 'short',
      hour: 'numeric',
      minute: '2-digit',
    });
  }
  if (minutes < -60) return `${Math.round(-minutes / 60)}h ago`;
  if (minutes < -1) return `${-minutes} min ago`;
  if (minutes <= 1) return 'Now';
  if (minutes < 60) return `in ${minutes} min`;
  return `in ${Math.round(minutes / 60)}h`;
}

/**
 * How a row describes the other person.
 *
 * Named from the reader's side, because "Bhavana" alone does not say whether
 * she is waiting on you or you on her — and that is the single most useful
 * thing on the row.
 */
export function partyLabel(item: ViewItem): string | null {
  if (!item.other_party_name) return null;
  return item.role === 'mine'
    ? `${item.other_party_name} asked`
    : `waiting on ${item.other_party_name}`;
}
