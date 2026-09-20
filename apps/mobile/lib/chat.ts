/**
 * Chat types and the merge rule the thread depends on.
 *
 * The view models come straight from the generated OpenAPI schema — the same
 * `MessageOut` the web app renders — so nothing here restates a server shape.
 *
 * `mergeMessages` deliberately matches the web app's behaviour: messages
 * arrive from history fetches, socket pushes and the user's own optimistic
 * sends, all three can overlap, and there must be exactly one rule for
 * resolving them. Two clients disagreeing about which copy of a message wins
 * is a bug that only shows up as a duplicate bubble on one platform.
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
 * Merge incoming messages into a list, keyed by id.
 *
 * Keyed by id rather than seq because an optimistic message has no seq yet —
 * the server assigns it. When the confirmation arrives it carries the same id,
 * so it replaces the placeholder in place instead of appearing beside it.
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

/**
 * How a conversation's time reads in a list: a clock today, a weekday this
 * week, a date beyond that. A list of forty rows all showing the same date is
 * forty rows carrying no information.
 */
export function formatListTime(iso: string | null | undefined): string {
  if (!iso) return '';
  const date = new Date(iso);
  const now = new Date();
  const sameDay = date.toDateString() === now.toDateString();
  if (sameDay) {
    return date.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
  }
  const days = (now.getTime() - date.getTime()) / 86_400_000;
  if (days < 7) return date.toLocaleDateString(undefined, { weekday: 'short' });
  return date.toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
}

/** Who, other than you, has read up to this sequence. */
export function readBy(
  members: ConversationMemberSummary[],
  viewerId: string,
  seq: number,
): ConversationMemberSummary[] {
  return members.filter((m) => m.user_id !== viewerId && m.last_read_seq >= seq);
}

/**
 * What a conversation is called for the person looking at it.
 *
 * A group carries its own title. A direct conversation has none — it is
 * "whoever the other person is", which the server cannot bake in because the
 * answer differs per member.
 */
export function conversationTitle(
  conversation: ConversationSummary,
  viewerId: string,
): string {
  if (conversation.title) return conversation.title;
  const other = conversation.members.find((m) => m.user_id !== viewerId);
  return other?.display_name ?? 'Conversation';
}

/** The other person in a direct conversation, if there is exactly one. */
export function otherMember(
  conversation: ConversationSummary,
  viewerId: string,
): ConversationMemberSummary | undefined {
  if (conversation.type !== 'direct') return undefined;
  return conversation.members.find((m) => m.user_id !== viewerId);
}

/** First letter for an avatar placeholder, upper-cased and never empty. */
export function initial(name: string): string {
  return (name.trim()[0] ?? '?').toUpperCase();
}
