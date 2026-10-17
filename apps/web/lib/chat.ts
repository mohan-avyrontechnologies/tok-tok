/**
 * Chat types and the merge rule everything on screen depends on.
 *
 * Messages arrive from three places — history fetches, socket pushes, and the
 * user's own optimistic sends — and all three can overlap. `mergeMessages` is
 * the single place that resolves them, so no view has to reason about
 * duplicates or ordering.
 */
import type { components } from '@toktok/api-client';

export type Message = components['schemas']['MessageOut'];
export type ConversationSummary = components['schemas']['ConversationSummary'];
export type ConversationMemberSummary = components['schemas']['ConversationMemberSummary'];

/** A message the user sent that the server has not confirmed yet. */
export interface PendingMessage extends Message {
  pending?: boolean;
  failed?: boolean;
}

/**
 * Everything a thread has loaded for one conversation, tagged with which.
 *
 * ## Why the tag is not optional
 *
 * `<Thread conversation={selected} />` sits in one place in the tree, so
 * selecting another chat does **not** remount it — React reuses the instance
 * and every piece of its state survives, with one prop changed. State that
 * does not say which conversation it belongs to is therefore state that will
 * eventually be shown under the wrong one.
 *
 * Which happened. The thread held a bare array and merged each page into it,
 * so opening a second chat merged that page into the first chat's messages
 * and the busiest conversation dominated every thread opened after it. It
 * was reported on the phone, whose thread screen is a tab route and has the
 * same shape for a different reason; this half had the same defect waiting.
 *
 * Kept in step with `apps/mobile/lib/chat.ts`, which carries the same four
 * functions. Two copies of one rule is the standing arrangement for this
 * module — see `mergeMessages` below — and the cost of it is exactly this:
 * a fix has to be made twice.
 */
export interface Loaded {
  /** The conversation id this data is about. The point of the whole type. */
  for: string;
  messages: PendingMessage[];
}

/** A conversation with nothing fetched for it yet. */
export function nothingLoaded(forId: string): Loaded {
  return { for: forId, messages: [] };
}

/**
 * What a view showing `id` may render out of `loaded`.
 *
 * Nothing, when the data is about another conversation. Derived rather than
 * cleared in an effect, because an effect runs after the render — a reset
 * there still paints the previous conversation's messages for one frame,
 * which is long enough to read.
 */
export function shownFor(loaded: Loaded, id: string): Loaded {
  return loaded.for === id ? loaded : nothingLoaded(id);
}

/**
 * Apply a change belonging to `forId`.
 *
 * When the held data is about a different conversation the change starts
 * from nothing rather than being merged on top of it.
 */
export function writeLoaded(
  prev: Loaded,
  forId: string,
  change: (base: Loaded) => Partial<Loaded>,
): Loaded {
  const base = prev.for === forId ? prev : nothingLoaded(forId);
  return { ...base, ...change(base) };
}

/**
 * Merge incoming messages into a list, keyed by id.
 *
 * Keyed by id rather than seq because an optimistic message has no seq yet —
 * the server assigns it. When the confirmation arrives it carries the same
 * id, so it replaces the placeholder in place instead of appearing beside it.
 */
export function mergeMessages(
  current: PendingMessage[],
  incoming: PendingMessage[],
): PendingMessage[] {
  if (incoming.length === 0) return current;

  const byId = new Map<string, PendingMessage>();
  for (const message of current) byId.set(message.id, message);
  for (const message of incoming) {
    const existing = byId.get(message.id);
    // A confirmed message always wins over a pending one; otherwise a
    // late-arriving history page could revert a bubble to "sending".
    if (existing?.pending && message.pending) {
      byId.set(message.id, { ...existing, ...message });
    } else {
      byId.set(message.id, message);
    }
  }

  return [...byId.values()].sort(compareMessages);
}

/**
 * Confirmed messages sort by sequence. Pending ones have no sequence yet, so
 * they sort last — which is also where they belong visually, at the bottom of
 * the thread the moment you press send.
 */
function compareMessages(a: PendingMessage, b: PendingMessage): number {
  const aPending = a.seq === 0 || a.pending;
  const bPending = b.seq === 0 || b.pending;
  if (aPending && bPending) return a.id.localeCompare(b.id);
  if (aPending) return 1;
  if (bPending) return -1;
  return a.seq - b.seq;
}

/** The highest confirmed sequence in a list — the client's sync position. */
export function highestSeq(messages: PendingMessage[]): number {
  let highest = 0;
  for (const message of messages) {
    if (!message.pending && message.seq > highest) highest = message.seq;
  }
  return highest;
}

export function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString(undefined, {
    hour: 'numeric',
    minute: '2-digit',
  });
}

export function formatDayLabel(iso: string): string {
  const date = new Date(iso);
  const today = new Date();
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);

  const sameDay = (a: Date, b: Date) => a.toDateString() === b.toDateString();
  if (sameDay(date, today)) return 'Today';
  if (sameDay(date, yesterday)) return 'Yesterday';
  return date.toLocaleDateString(undefined, { day: 'numeric', month: 'long' });
}

/** Who, other than you, has read up to this sequence. */
export function readBy(
  members: ConversationMemberSummary[],
  viewerId: string,
  seq: number,
): ConversationMemberSummary[] {
  return members.filter((m) => m.user_id !== viewerId && m.last_read_seq >= seq);
}
