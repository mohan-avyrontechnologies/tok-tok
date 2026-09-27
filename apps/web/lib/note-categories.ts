/**
 * The seven ways to look at what you have agreed to.
 *
 * Three of them — today, overdue, upcoming — are decided by the server,
 * because "today" is a fact about the reader's timezone and two clients
 * working it out independently is two chances to disagree about which day
 * an 11:30 PM reminder belongs to.
 *
 * The other four are pure predicates over fields every reminder already
 * carries, so they are derived here rather than fetched. That is why
 * switching category is instant and costs no request.
 *
 * The same seven names and the same order appear in `apps/mobile/lib/
 * note-categories.ts`. Kept as two small files rather than a shared
 * package: what has to match across the two runtimes is the vocabulary,
 * and a package for forty lines buys indirection rather than safety.
 *
 * Not translated, deliberately — the rest of this panel is English-only for
 * the same reason, which `reminder-panel.tsx` explains: the title shown on
 * a confirmation card is the text that gets saved, so the chrome around it
 * must not read as a translation of something else.
 */

export type Category =
  | 'today'
  | 'overdue'
  | 'upcoming'
  | 'follow_ups'
  | 'promises'
  | 'recurring'
  | 'completed';

export interface CategoryDef {
  readonly key: Category;
  readonly label: string;
  /** Shown when the category is empty. Says what would fill it. */
  readonly empty: string;
}

/**
 * Order is deliberate: what is due now, what was missed, what is coming —
 * then the kinds, then the archive. Not alphabetical, and not the order
 * they were built in.
 */
export const CATEGORIES: readonly CategoryDef[] = [
  { key: 'today', label: 'Today', empty: 'Nothing left today.' },
  { key: 'overdue', label: 'Overdue', empty: 'Nothing overdue.' },
  { key: 'upcoming', label: 'Upcoming', empty: 'Nothing coming up.' },
  {
    key: 'follow_ups',
    label: 'Follow-ups',
    empty:
      'Follow-ups appear here when Tok-Tok notices someone is waiting on you in a chat. That part is still being built.',
  },
  {
    key: 'promises',
    label: 'Promises',
    empty:
      'Promises appear here when someone commits to something in a chat — what they said, and by when. That part is still being built.',
  },
  { key: 'recurring', label: 'Recurring', empty: 'Nothing repeats yet.' },
  { key: 'completed', label: 'Completed', empty: 'Nothing finished yet.' },
] as const;

interface Categorisable {
  status: string;
  type?: string;
  recurrence?: unknown;
}

/** Which reminders belong in a category, given what the server sent. */
export function select<T extends Categorisable>(
  category: Category,
  buckets: { today: T[]; overdue: T[]; upcoming: T[]; all: T[] },
): T[] {
  switch (category) {
    case 'today':
      return buckets.today;
    case 'overdue':
      return buckets.overdue;
    case 'upcoming':
      return buckets.upcoming;
    case 'follow_ups':
      return buckets.all.filter((r) => r.type === 'follow_up' && r.status !== 'completed');
    case 'promises':
      return buckets.all.filter((r) => r.type === 'promise' && r.status !== 'completed');
    case 'recurring':
      // A repeat rule, not a type. `type === 'recurring'` exists in the
      // schema and nothing writes it — `recurrence` is what the scheduler
      // actually reads, so it is what this counts.
      return buckets.all.filter((r) => r.recurrence != null && r.status !== 'completed');
    case 'completed':
      return buckets.all.filter((r) => r.status === 'completed');
  }
}
