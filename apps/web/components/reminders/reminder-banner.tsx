'use client';

/**
 * The thing that appears when a reminder comes due.
 *
 * The worker's sweep emits `reminder:due` into the owner's own room; this
 * listens for it and puts the reminder on screen. It sits at the page level
 * rather than inside the reminders panel because a reminder has to arrive
 * whether or not the user happens to be looking at their list.
 *
 * This is the in-app half of delivery. Push is the other half and goes out
 * from the worker through the provider registry — neither knows about the
 * other, so a phone that is asleep still gets told.
 */

import { useCallback, useEffect, useState } from 'react';

import { api } from '@/lib/api';
import { useEnglishT } from '@/lib/i18n';
import { useSocketEvent } from '@/lib/socket';

interface Due {
  reminderId: string;
  title: string;
  dueLabel: string;
  recurring: boolean;
}

export function ReminderBanner({ onOpen }: { onOpen: () => void }) {
  const t = useEnglishT();
  const [queue, setQueue] = useState<Due[]>([]);

  useSocketEvent('reminder:due', (payload) => {
    setQueue((current) =>
      // Two sweeps cannot deliver the same reminder, but a reconnect can
      // replay one. Keying by id keeps a duplicate from stacking up twice.
      current.some((item) => item.reminderId === payload.reminder_id)
        ? current
        : [
            ...current,
            {
              reminderId: payload.reminder_id,
              title: payload.title,
              dueLabel: payload.due_label,
              recurring: payload.recurring,
            },
          ],
    );
  });

  const dismiss = useCallback((reminderId: string) => {
    setQueue((current) => current.filter((item) => item.reminderId !== reminderId));
  }, []);

  const act = useCallback(
    async (reminderId: string, action: 'complete' | 'snooze') => {
      const target = { params: { path: { reminder_id: reminderId } } };
      if (action === 'complete') {
        await api.POST('/v1/reminders/{reminder_id}/complete', target);
      } else {
        await api.POST('/v1/reminders/{reminder_id}/snooze', {
          ...target,
          body: { minutes: 10 },
        });
      }
      dismiss(reminderId);
    },
    [dismiss],
  );

  // Ask the browser once, and only after a reminder has actually arrived —
  // a permission prompt on page load, before the user has set anything, is
  // the kind of thing people deny permanently.
  useEffect(() => {
    if (queue.length === 0) return;
    if (typeof Notification === 'undefined') return;
    if (Notification.permission === 'default') void Notification.requestPermission();
  }, [queue.length]);

  useEffect(() => {
    if (typeof Notification === 'undefined' || Notification.permission !== 'granted') return;
    const latest = queue.at(-1);
    if (!latest) return;
    // A tab in the background is the case this exists for; the banner alone
    // would go unseen.
    if (typeof document !== 'undefined' && document.visibilityState === 'visible') return;
    new Notification(t('reminders.dueNow'), { body: latest.title, tag: latest.reminderId });
  }, [queue, t]);

  if (queue.length === 0) return null;

  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-4 z-[60] flex flex-col items-center gap-2 px-4">
      {queue.map((due) => (
        <div
          key={due.reminderId}
          role="status"
          className="tt-rise pointer-events-auto flex w-full max-w-[26rem] flex-col gap-2 rounded-xl border border-accent/40 bg-surface p-4 shadow-lg"
        >
          <span className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-accent-ink">
            {t('reminders.dueNow')}
          </span>
          <button
            type="button"
            onClick={() => {
              dismiss(due.reminderId);
              onOpen();
            }}
            className="text-left text-[16px] font-semibold text-ink"
          >
            {due.title}
          </button>
          <span className="text-[12.5px] text-ink-soft">{due.dueLabel}</span>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void act(due.reminderId, 'complete')}
              className="rounded-full bg-accent px-3 py-1 text-[12.5px] font-medium text-white transition-transform hover:brightness-110 active:scale-95"
            >
              {t('reminders.done')}
            </button>
            <button
              type="button"
              onClick={() => void act(due.reminderId, 'snooze')}
              className="rounded-full border border-rule px-3 py-1 text-[12.5px] text-ink-mid transition-colors hover:border-accent hover:text-ink"
            >
              {t('reminders.snooze10')}
            </button>
            <button
              type="button"
              onClick={() => dismiss(due.reminderId)}
              className="ml-auto text-[12.5px] text-ink-soft transition-colors hover:text-ink"
            >
              {t('voice.close')}
            </button>
          </div>
        </div>
      ))}
    </div>
  );
}
