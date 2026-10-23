/**
 * The ledger, on the client.
 *
 * Everything about money that could be computed in two places is computed in
 * one — the server. Amounts arrive both as integers of minor units and as
 * formatted strings; balances arrive netted, signed, and with the sentence to
 * print already written. The reason is the same in every case: a direction is
 * the one thing about money that is easy to render backwards, and one wrong
 * rendering of "you owe Hari" has somebody chasing a friend for money they
 * themselves owe.
 *
 * So this file holds no arithmetic and no phrasing. It fetches, it acts, and
 * it refetches.
 */
import { useCallback, useEffect, useState } from 'react';

import type { components } from '@toktok/api-client';

import { api, errorMessage, UNREACHABLE } from './api';

export type Entry = components['schemas']['EntryOut'];
export type Balance = components['schemas']['Balance'];
export type Payment = components['schemas']['PaymentOut'];
/** Which way a debt points. Taken off the entry rather than imported as its
 *  own name: `Direction` is an inline union in the generated schema, and
 *  reading it from the field that uses it cannot drift from it. */
export type Direction = Entry['direction'];

export interface NewEntry {
  direction: Direction;
  amount: string;
  /** Defaulted on the way out rather than here, so the request always names
   *  one: the server has no default currency and refuses to guess. */
  currency?: string;
  counterparty_id?: string | null;
  counterparty_name?: string | null;
  note?: string | null;
  due_text?: string | null;
}

export function useLedger() {
  const [balances, setBalances] = useState<Balance[]>([]);
  const [entries, setEntries] = useState<Entry[]>([]);
  const [closed, setClosed] = useState<Entry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const { data, error: failed } = await api.GET('/v1/ledger', {});
      if (failed || !data) {
        setError(errorMessage(failed, 'The ledger could not be loaded.'));
        return;
      }
      setBalances(data.balances);
      setEntries(data.entries);
      setClosed(data.closed ?? []);
      setError(null);
    } catch {
      setError(UNREACHABLE);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  /**
   * Act on one entry, then re-read.
   *
   * Not optimistic, unlike the task list. A ledger action changes a number
   * somebody is reading, and the server decides several things the client
   * cannot predict — whether a payment closes the entry, what is left, how
   * the balance now reads. Guessing and correcting a second later would show
   * two different amounts for the same debt, which on this screen is worse
   * than a moment of waiting.
   */
  const act = useCallback(
    async (
      entry: Entry,
      action: 'pay' | 'settle' | 'reopen' | 'undo' | 'delete',
      amount?: string,
    ): Promise<string | null> => {
      setError(null);
      const target = { params: { path: { entry_id: entry.id } } };
      try {
        const { error: failed } =
          action === 'delete'
            ? await api.DELETE('/v1/ledger/{entry_id}', target)
            : action === 'undo'
              ? await api.POST('/v1/ledger/{entry_id}/undo', target)
              : action === 'reopen'
                ? await api.POST('/v1/ledger/{entry_id}/reopen', target)
                : await api.POST('/v1/ledger/{entry_id}/pay', {
                    ...target,
                    // Settle sends no amount at all, which the server reads as
                    // "the whole outstanding balance". One request shape for
                    // both, so the two cannot disagree about when an entry
                    // closes.
                    body: action === 'pay' && amount ? { amount } : {},
                  });
        if (failed) {
          const why = errorMessage(failed, 'That could not be saved.');
          setError(why);
          return why;
        }
      } catch {
        setError(UNREACHABLE);
        return UNREACHABLE;
      }
      await refresh();
      return null;
    },
    [refresh],
  );

  const add = useCallback(
    async (fields: NewEntry): Promise<string | null> => {
      setError(null);
      try {
        const { error: failed } = await api.POST('/v1/ledger', {
          body: { currency: 'INR', ...fields },
        });
        if (failed) {
          const why = errorMessage(failed, 'That could not be saved.');
          setError(why);
          return why;
        }
      } catch {
        setError(UNREACHABLE);
        return UNREACHABLE;
      }
      await refresh();
      return null;
    },
    [refresh],
  );

  return { balances, entries, closed, loading, error, setError, refresh, act, add };
}
