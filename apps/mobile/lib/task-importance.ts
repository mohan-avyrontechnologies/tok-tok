/**
 * How insistent a task is allowed to be, as something a person can change.
 *
 * The vocabulary lives here rather than in a component because the words are
 * a promise about what the phone will do, and a promise made in two places
 * is two promises.
 *
 * ## What changed, and why the copy had to
 *
 * `medical` used to override quiet hours, and this file existed mostly to
 * warn about that: a model labelling a slide deck as medical produced a
 * three in the morning alarm about a slide. Nothing ignores quiet hours now
 * — see `ignores_quiet_hours` on the server — so the warning became a lie,
 * and a lie on a picker is worse than no picker. Medical is still the most
 * insistent setting; it waits until morning like everything else.
 *
 * ## Why it is on the row
 *
 * It was only ever on the confirmation card, and the card is gone. That left
 * the model's reading of "medical" final, which is the wrong reading to make
 * permanent: the sentence that produces it is often a sentence about
 * somebody else's tablets.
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
  // No longer the one that overrides quiet hours — nothing does. Said as a
  // reassurance rather than left out, because this is the setting people
  // hesitate over, and "it will not wake you" is the thing they want to
  // know before choosing it.
  medical: 'Every 5 minutes, and it still waits for your quiet hours to end.',
};

/** Whatever arrived, as something this module knows. */
export function importanceOf(raw: string | null | undefined): Importance {
  return IMPORTANCES.includes(raw as Importance) ? (raw as Importance) : DEFAULT_IMPORTANCE;
}

/**
 * Whether anything this insistent can arrive during quiet hours.
 *
 * Always false, and kept as a function rather than deleted because that is
 * the honest shape of the answer: the question "can this wake me" is a fair
 * one to ask of an importance, and the answer is now no for all three.
 *
 * It returned true for `medical`, which was correct until quiet hours began
 * applying to everything. A caller that still asks gets told the truth; a
 * caller that assumed the old answer and showed a warning now shows none.
 */
export function wakesYouUp(_importance: Importance): boolean {
  return false;
}
