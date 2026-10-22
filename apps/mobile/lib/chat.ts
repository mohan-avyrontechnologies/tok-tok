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
export type MessagePreview = components['schemas']['MessagePreview'];
export type ConversationSummary = components['schemas']['ConversationSummary'];
export type ConversationMemberSummary = components['schemas']['ConversationMemberSummary'];

/** A message the user sent that the server has not confirmed yet. */
export interface PendingMessage extends Message {
  pending?: boolean;
  failed?: boolean;
}

/**
 * What a conversation's last message reads as in the list.
 *
 * ## Why this is a named function and not a chain of ternaries
 *
 * It has been wrong twice, the same way both times: the chain handled the
 * types somebody remembered and then fell back to `body`, so every type that
 * carries no body landed on "No messages yet" — over a message that had just
 * arrived. First a system message ("Abhilash added Uday"); then a shared
 * location, reported from the field. The web half had only handled `system`,
 * so four types read as an empty conversation there.
 *
 * The rule that prevents a third instance is not "remember to add a branch".
 * It is that **every message type with no body has a word of its own**, and
 * that is now checkable: `chat-preview.test.ts` walks the type union and
 * fails if any of them falls through.
 *
 * Deliberately does not read `meta`. The sentence a system message turns into
 * needs the event, which only the thread has — "Group updated" is the honest
 * summary for a list, and it is what the web says too.
 */
export function previewOf(
  conversation: Pick<ConversationSummary, 'type' | 'members' | 'last_message'>,
  memberCount?: (count: number) => string,
): string {
  const last = conversation.last_message;
  if (last?.deleted_at) return 'Message deleted';

  switch (last?.type) {
    case 'system':
      return 'Group updated';
    case 'voice':
      return 'Voice message';
    case 'image':
      return 'Photo';
    case 'file':
      return 'Document';
    case 'location':
      // A share carries no body: the coordinates are a row in another table,
      // so a thread of two hundred messages does not fetch two hundred of
      // them.
      return 'Location';
    case 'text':
    case undefined:
      break;
  }

  if (last?.body) return last.body;

  // Nothing has arrived. For a brand-new group its size is more use than "No
  // messages yet", and it says the group is real.
  if (conversation.type === 'group') {
    const count = conversation.members.length;
    return memberCount ? memberCount(count) : `${count} members`;
  }
  return 'No messages yet';
}

/**
 * Everything a thread has loaded for one conversation, tagged with which.
 *
 * ## Why the tag is not optional
 *
 * The thread screen is a route in the tab navigator, so it is **not
 * remounted** when a different chat is opened — `router.push` changes the
 * `id` param on the same component instance and every piece of its state
 * survives. State that does not say which conversation it belongs to is
 * therefore state that will eventually be shown under the wrong one.
 *
 * That is not hypothetical. The thread held a bare array and merged each
 * page into it, so opening a second chat merged that page into the first
 * chat's messages: three different chats all showed the same eighty-seven
 * messages from the busiest of them, while the chat list — a screen that
 * *is* remounted — showed three correct previews.
 */
export interface Loaded {
  /** The conversation id this data is about. The point of the whole type. */
  for: string;
  conversation: ConversationSummary | null;
  messages: PendingMessage[];
  hasMore: boolean;
}

/** A conversation with nothing fetched for it yet. */
export function nothingLoaded(forId: string): Loaded {
  return { for: forId, conversation: null, messages: [], hasMore: false };
}

/**
 * What a screen showing `id` may render out of `loaded`.
 *
 * Nothing, when the data is about another conversation. Derived rather than
 * reset in an effect, because an effect runs after the render — a reset
 * there still paints the previous conversation's messages for one frame,
 * which is long enough to read and exactly the bug.
 */
export function shownFor(loaded: Loaded, id: string): Loaded {
  return loaded.for === id ? loaded : nothingLoaded(id);
}

/**
 * Apply a change belonging to `forId`.
 *
 * When the held data is about a different conversation the change starts
 * from nothing instead of being merged on top — which is what merging
 * across conversations should always have done. The caller is responsible
 * for not applying changes for a chat that has been left; see `writeFor` in
 * the thread screen.
 */
export function writeLoaded(
  prev: Loaded,
  forId: string,
  change: (base: Loaded) => Partial<Loaded>,
): Loaded {
  const base = prev.for === forId ? prev : nothingLoaded(forId);
  return { ...base, ...change(base) };
}

/** What React's state setters accept: a value, or a function of the old one. */
export type Next<T> = T | ((current: T) => T);

export function resolve<T>(next: Next<T>, current: T): T {
  return typeof next === 'function' ? (next as (current: T) => T)(current) : next;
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
