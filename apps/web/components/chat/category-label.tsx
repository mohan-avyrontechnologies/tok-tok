'use client';

/**
 * The small word on a message saying what kind of thing it is.
 *
 * Only on the few that earned one. `personal` and `other` are between them
 * most of chat, and a label on every message is not a label — it is a
 * column of noise that teaches people to stop looking at it. The whole
 * value is that a labelled message stands out from the ones around it.
 *
 * Three tones rather than eight colours, decided in `@toktok/contracts` so
 * both platforms agree. `urgent` is the only one allowed to pull the eye
 * across a screen; everything else is information rather than alarm, and a
 * palette where six things shout is a palette where nothing does.
 */

import { categoryLabel, categoryTone, worthLabelling } from '@toktok/contracts';

import { useI18n } from '@/lib/i18n';

const TONES = {
  alarm: 'border-danger/40 bg-danger-wash text-danger',
  notable: 'border-accent/30 bg-accent/10 text-accent-ink',
  quiet: 'border-rule bg-surface-raised text-ink-soft',
} as const;

export function CategoryLabel({ category }: { category: string | null | undefined }) {
  const { language } = useI18n();
  // Null for three different reasons — not classified yet, nothing to
  // classify, the classifier could not be reached — and all three mean the
  // same thing here, which is nothing to draw.
  if (!worthLabelling(category)) return null;

  return (
    <span
      className={`rounded-full border px-1.5 py-px text-[10.5px] font-medium ${TONES[categoryTone(category)]}`}
    >
      {categoryLabel(category, language)}
    </span>
  );
}
