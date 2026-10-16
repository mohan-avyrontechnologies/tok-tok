/**
 * Four ways to look at what you have agreed to, replacing seven.
 *
 * The old seven — Today, Overdue, Upcoming, Follow-ups, Promises, Recurring,
 * Completed — were all derived from `reminders`, a table with no concept of
 * an assigner. So they could show "you promised X" and could not show "B owes
 * you X" at any cost, and seven navigational choices for what is really one
 * list was the screen's actual problem.
 *
 * These four each answer a question a person actually has. Upcoming and
 * Recurring fold into **Mine** with a date on the row; Follow-ups and
 * Promises were kinds rather than views and are now a state on the row.
 *
 * Unlike the seven, these are **not** derived on the phone. The server sends
 * them already split, because `today` is a fact about the reader's timezone
 * and two clients working it out independently is two chances to disagree
 * about which day an 11:30 PM deadline belongs to — and because these merge
 * two tables, which is not a filter a client should be reimplementing.
 *
 * The same four names and the same order appear in `apps/web/lib/
 * obligation-views.ts`. Kept as two small files rather than a shared package,
 * for the reason the categories were: what has to match across the two
 * runtimes is the vocabulary, and a package for thirty lines buys
 * indirection rather than safety.
 *
 * English only on screen, like the rest of this section.
 */

export type ViewKey = 'suggested' | 'today' | 'mine' | 'theirs' | 'done';

export interface ViewDef {
  readonly key: ViewKey;
  readonly label: string;
  /** Shown when the view is empty. Says what would fill it. */
  readonly empty: string;
}

/**
 * Order is deliberate: what needs me now, then what I owe, then what I am
 * owed, then what happened. Today first because it is the answer to the
 * question people open this screen with.
 *
 * Still four, and `suggested` is deliberately not among them. Four fit across
 * a phone without scrolling, which is most of the point of there being four
 * rather than seven — and a fifth would cost that for a view which is empty
 * for most people most of the time.
 *
 * Suggestions get a section above the tabs instead, which suits them better
 * anyway: they are the only rows here *blocked on the reader*, they appear in
 * bursts after a recording, and they go away once decided. A tab that is
 * usually empty hides them; a section that appears only when there is
 * something to decide cannot be missed.
 */
export const VIEWS: readonly ViewDef[] = [
  { key: 'today', label: 'Today', empty: 'Nothing needs you today.' },
  { key: 'mine', label: 'Mine', empty: 'You are not on the hook for anything.' },
  {
    key: 'theirs',
    label: 'Theirs',
    // No "still being built" here. This is the view the old model could not
    // express, and saying so is more useful than an apology.
    empty:
      'Nobody owes you anything. When you ask someone for something in a chat, it appears here.',
  },
  { key: 'done', label: 'Done', empty: 'Nothing finished in the last 30 days.' },
] as const;

/**
 * The suggestions section, which is not one of the four views.
 *
 * Its copy lives here beside them because it is the same vocabulary and the
 * web client needs the same words — but it is exported separately so that
 * anything iterating `VIEWS` to draw tabs cannot accidentally draw a fifth.
 */
export const SUGGESTED = {
  key: 'suggested',
  label: 'To confirm',
  /** Singular and plural, because a count of one is the common case. */
  heading: (count: number) => (count === 1 ? '1 task to confirm' : `${count} tasks to confirm`),
  explain:
    'Tok-Tok heard these in a recording. Nothing will remind you until you confirm them.',
} as const;
