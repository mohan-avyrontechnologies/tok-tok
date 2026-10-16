/**
 * How insistent a task is allowed to be, as something a person can change.
 *
 * The vocabulary and the warnings live here rather than in the card, because
 * the words are the whole safety mechanism. `medical` is reminded every five
 * minutes *and* overrides the person's quiet hours — so a model that labels a
 * deck as medical produces a three in the morning alarm about a slide.
 *
 * That risk is why this is on the confirm card at all. The extraction prompt
 * is told what the answer costs, which helps and does not settle it; the
 * person confirming is the last place a wrong label can be caught cheaply,
 * and catching it there is enormously better than catching it at 3 a.m.
 *
 * Kept as data rather than a component so the copy can be tested, and so the
 * web client gets the same words when its turn comes.
 */

export type Importance = 'normal' | 'important' | 'medical';

export const IMPORTANCES: readonly Importance[] = ['normal', 'important', 'medical'] as const;

export const DEFAULT_IMPORTANCE: Importance = 'normal';

/** The word on the badge. Short, because it sits inside a row. */
export const IMPORTANCE_LABELS: Record<Importance, string> = {
  normal: 'Normal',
  important: 'Important',
  medical: 'Medical',
};

/**
 * What choosing it actually does, in one line.
 *
 * Phrased as consequences rather than categories. "Important" tells somebody
 * nothing; "every 5 minutes until you mark it done" tells them whether they
 * want it.
 */
export const IMPORTANCE_EFFECTS: Record<Importance, string> = {
  normal: 'Reminds you every 15 minutes until you mark it done.',
  important: 'Reminds you every 5 minutes until you mark it done.',
  medical: 'Every 5 minutes, and it will reach you during your quiet hours.',
};

/** Whatever arrived, as something this module knows. */
export function importanceOf(raw: string | null | undefined): Importance {
  return IMPORTANCES.includes(raw as Importance) ? (raw as Importance) : DEFAULT_IMPORTANCE;
}

/**
 * Whether choosing this is worth a second look before confirming.
 *
 * Only `medical`, and only because it is the one that can wake somebody. The
 * card uses this to decide whether to say so; it does not block anything,
 * because somebody who means medical means it.
 */
export function wakesYouUp(importance: Importance): boolean {
  return importance === 'medical';
}
