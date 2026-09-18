'use client';

import { useState } from 'react';

import { api, errorMessage } from '@/lib/api';
import { useI18n, useT } from '@/lib/i18n';

/**
 * Reading a message that is not in your language.
 *
 * Two affordances, shown only when they can do something: translate it, and
 * have it read aloud. Both are per-reader — the sender wrote in their own
 * language and nothing here changes what they sent.
 *
 * Neither action is offered eagerly. Translating every message on arrival
 * would be a bill per message per reader for a feature most people use
 * occasionally, so it waits to be asked.
 */
export function MessageLanguageActions({
  messageId,
  onTranslated,
  translation,
  onClear,
}: {
  messageId: string;
  translation: string | null;
  onTranslated: (text: string, translated: boolean) => void;
  onClear: () => void;
}) {
  const t = useT();
  const { language } = useI18n();
  const [busy, setBusy] = useState<'translate' | 'speak' | null>(null);
  const [note, setNote] = useState<string | null>(null);

  async function translate() {
    setBusy('translate');
    setNote(null);
    const result = await api.POST('/v1/messages/{message_id}/translate', {
      params: { path: { message_id: messageId } },
      body: { target_language: language },
    });
    setBusy(null);

    if (result.error || !result.data) {
      setNote(errorMessage(result.error, 'Could not translate that.'));
      return;
    }
    if (!result.data.translated) {
      // Saying so beats showing an identical copy underneath the original.
      setNote(t('message.alreadyInYourLanguage'));
      return;
    }
    onTranslated(result.data.text, true);
  }

  async function speak() {
    setBusy('speak');
    setNote(null);
    const result = await api.POST('/v1/messages/{message_id}/speak', {
      params: { path: { message_id: messageId } },
      body: { target_language: language, translate_first: true },
    });
    setBusy(null);

    if (result.error || !result.data) {
      setNote(errorMessage(result.error, 'Could not read that aloud.'));
      return;
    }
    if (!result.data.available || !result.data.url) {
      // The synthesis provider is a stub until real credentials exist. Being
      // told is better than a player that fails without explanation.
      setNote(t('message.speechUnavailable'));
      return;
    }
    await new Audio(result.data.url).play().catch(() => setNote(t('message.speechUnavailable')));
  }

  return (
    <span className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
      {translation ? (
        <button
          type="button"
          onClick={onClear}
          className="text-[11.5px] font-medium text-accent-ink underline-offset-2 hover:underline"
        >
          {t('message.showOriginal')}
        </button>
      ) : (
        <button
          type="button"
          onClick={() => void translate()}
          disabled={busy !== null}
          className="text-[11.5px] font-medium text-accent-ink underline-offset-2 hover:underline disabled:opacity-60"
        >
          {busy === 'translate' ? t('message.translating') : t('message.translate')}
        </button>
      )}

      <button
        type="button"
        onClick={() => void speak()}
        disabled={busy !== null}
        className="flex items-center gap-1 text-[11.5px] font-medium text-accent-ink underline-offset-2 hover:underline disabled:opacity-60"
      >
        <svg viewBox="0 0 24 24" className="size-3" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
          <path d="M11 5 6 9H3v6h3l5 4zM16 9a4 4 0 0 1 0 6" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
        {t('message.listen')}
      </button>

      {note && (
        <span aria-live="polite" className="text-[11.5px] text-ink-soft">
          {note}
        </span>
      )}
    </span>
  );
}
