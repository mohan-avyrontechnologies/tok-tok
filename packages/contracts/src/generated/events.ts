/**
 * GENERATED FILE — DO NOT EDIT.
 *
 * Produced by `npm run generate` from the Pydantic models in
 * services/api. Change the Python models, then regenerate.
 */

export interface SocketPayloadRegistry {
  AttachmentRef: AttachmentRef;
  ConversationCreatedPayload: ConversationCreatedPayload;
  ConversationJoinPayload: ConversationJoinPayload;
  LocationEndedPayload: LocationEndedPayload;
  LocationUpdatedPayload: LocationUpdatedPayload;
  MessageAnnouncedPayload: MessageAnnouncedPayload;
  MessageClassifiedPayload: MessageClassifiedPayload;
  MessageNewPayload: MessageNewPayload;
  MessageReadPayload: MessageReadPayload;
  MessageSendPayload: MessageSendPayload;
  MessageTranslatedPayload: MessageTranslatedPayload;
  MessageUpdatedPayload: MessageUpdatedPayload;
  ObligationChangedPayload: ObligationChangedPayload;
  ObligationDuePayload: ObligationDuePayload;
  PresenceUpdatePayload: PresenceUpdatePayload;
  ReceiptUpdatePayload: ReceiptUpdatePayload;
  ReminderChangedPayload: ReminderChangedPayload;
  ReminderDuePayload: ReminderDuePayload;
  RoutingCandidate: RoutingCandidate;
  RoutingSuggestionPayload: RoutingSuggestionPayload;
  TypingPayload: TypingPayload;
  TypingPingPayload: TypingPingPayload;
  VoiceNoteInput: VoiceNoteInput;
  VoiceTranscribedPayload: VoiceTranscribedPayload;
}
/**
 * What the client names after uploading.
 *
 * Only the key and the original filename: everything else about the object
 * is read back from storage, because the client's claims are not evidence.
 */
export interface AttachmentRef {
  original_filename?: string | null;
  storage_key: string;
}
/**
 * Someone opened a conversation that includes you.
 *
 * Sockets join their conversation rooms at connect time, so a conversation
 * created afterwards has no room membership for anyone who was already
 * online. This tells them to join, which is what makes "message someone for
 * the first time" arrive live rather than on their next reload.
 */
export interface ConversationCreatedPayload {
  conversation_id: string;
  created_by: string;
}
export interface ConversationJoinPayload {
  conversation_id: string;
}
/**
 * A live share stopped.
 *
 * Separate from the update, because the recipient's map has to stop
 * expecting more. A share that simply goes quiet is indistinguishable from
 * one that broke, and the difference is the whole reason somebody watches
 * it.
 *
 * ``reason`` is carried because the four are not interchangeable on screen:
 * "sharing ended" for a deliberate stop, an end time for an expiry, and
 * something the *sender* needs telling about when permission was withdrawn.
 */
export interface LocationEndedPayload {
  conversation_id: string;
  ended_at: string;
  message_id: string;
  reason: string;
  share_id: string;
}
/**
 * A live share moved.
 *
 * Into the conversation's room, because a share is visible to exactly the
 * people the conversation is — the message carries the permission and there
 * is no second model for it.
 *
 * Carries the position and nothing else about the message. A client that
 * does not have the thread open ignores it; one that does moves a marker.
 */
export interface LocationUpdatedPayload {
  accuracy_m?: number | null;
  conversation_id: string;
  latitude: number;
  longitude: number;
  message_id: string;
  recorded_at: string;
  share_id: string;
}
/**
 * Said out loud to one person, in their own words.
 *
 * Sent to a user room rather than a conversation room, which is the point:
 * the line has the recipient's name in it and is in their language, and in
 * a group only the people a message was actually aimed at should hear
 * anything. Broadcasting it would both say the wrong name and tell the
 * whole room who was addressed.
 *
 * Only reaches somebody with the app open. The same decision for a phone
 * that is not produces a push notification instead, carrying the same
 * line — two transports for one announcement, because a tab can speak and
 * a closed app cannot.
 */
export interface MessageAnnouncedPayload {
  category: string;
  conversation_id: string;
  language?: string | null;
  line: string;
  message_id: string;
}
/**
 * The label, once the worker has decided on one.
 *
 * A event of its own rather than a `message:updated`, and the reason is
 * narrow and important: `message:updated` carries the body, and every
 * client applies it. A classification does not know the body — it is not
 * an edit — so reusing that event would mean sending `body: null` and
 * watching every open thread blank its own messages.
 *
 * Carries the minimum: which message, and what it is. Arrives a moment
 * after the words do, because the model runs after delivery.
 */
export interface MessageClassifiedPayload {
  category: string;
  conversation_id: string;
  id: string;
}
export interface MessageNewPayload {
  attachments?: {
    [k: string]: unknown;
  }[];
  body?: string | null;
  conversation_id: string;
  created_at: string;
  emitted_at?: string | null;
  id: string;
  meta?: {
    [k: string]: unknown;
  };
  reply_to_id?: string | null;
  sender_id: string | null;
  seq: number;
  type: 'text' | 'voice' | 'image' | 'file' | 'system';
  voice?: {
    [k: string]: unknown;
  } | null;
}
export interface MessageReadPayload {
  conversation_id: string;
  last_read_seq: number;
}
export interface MessageSendPayload {
  attachments?: AttachmentRef[];
  body?: string | null;
  conversation_id: string;
  id: string;
  reply_to_id?: string | null;
  type?: 'text' | 'voice' | 'image' | 'file';
  voice?: VoiceNoteInput | null;
}
export interface VoiceNoteInput {
  duration_ms: number;
  /**
   * @maxItems 512
   */
  waveform_peaks?: number[];
}
/**
 * The message rendered in one language, once the worker has made it.
 *
 * Its own event for the same reason `message:classified` is: `message:updated`
 * carries the body and every client applies it, so announcing a translation
 * through it would overwrite the original with a rendering — and the
 * original is the record.
 *
 * Sent to the conversation rather than to one reader. Everybody in a group
 * who chose this language wants the same text, and a client simply ignores
 * a language that is not the one it is showing.
 *
 * Arrives a moment after the words do, which is the intended order. A
 * message is readable the instant it lands and readable *in your language*
 * a second later; the alternative is a thread that shows nothing until a
 * model answers.
 */
export interface MessageTranslatedPayload {
  conversation_id: string;
  id: string;
  language: string;
  text: string;
}
export interface MessageUpdatedPayload {
  body?: string | null;
  conversation_id: string;
  deleted_at?: string | null;
  edited_at?: string | null;
  id: string;
  seq: number;
}
/**
 * An obligation moved, here or on another device or by the sweep.
 *
 * `change` is the state machine's own vocabulary rather than a second set of
 * words — `core.obligations.Event` plus the two the engine reports for rows
 * appearing and being corrected. A client that wants to know what happened
 * reads the event; one that only wants to refetch ignores it.
 *
 * ## This list is load-bearing, and it has already bitten once
 *
 * A closed `Literal` means a value missing from it is a *validation error*,
 * raised inside the broadcast that every mutating endpoint calls on its way
 * out. So adding an event to the machine and forgetting this list does not
 * produce a wrong label on a socket event — it produces a 500 from the
 * endpoint that did the work, after the work has been committed.
 *
 * That is what happened to `confirmed`, `dismissed` and `triggered`: the
 * database row moved correctly, the response never came back, and the phone
 * showed nothing at all because the two call sites also ignored the error.
 *
 * So: a new `machine.Event` needs a line here. There is a test that fails
 * if one is missing — and until item 7 it only spot-checked six of them,
 * which is why `occurrence_completed` was added to the machine and not to
 * this list. It now compares the whole set.
 */
export interface ObligationChangedPayload {
  change:
    | 'created'
    | 'updated'
    | 'accepted'
    | 'promised'
    | 'declined'
    | 'completed'
    | 'cancelled'
    | 'reassigned'
    | 'snoozed'
    | 'occurrence_completed'
    | 'paused'
    | 'resumed'
    | 'revived'
    | 'due_soon'
    | 'overdue'
    | 'abandoned'
    | 'unacknowledged'
    | 'confirmed'
    | 'dismissed'
    | 'triggered'
    | 'deleted';
  obligation_id: string;
  state: string;
}
/**
 * Something somebody owes needs attention now.
 *
 * Carries enough to draw the row without a round trip, because this arrives
 * as a banner and a banner that has to fetch before it can say anything is a
 * banner that appears blank first.
 *
 * `role` is the one field a reminder has no equivalent of, and the reason
 * this is its own event: the same obligation reaches two people for opposite
 * reasons. The owner is being asked to do something; the person waiting is
 * being told it is late. One payload, read differently, beats two events
 * that would drift apart.
 */
export interface ObligationDuePayload {
  counterparty?: string | null;
  deadline_at?: string | null;
  deadline_label?: string;
  kind: string;
  language?: string | null;
  line?: string;
  obligation_id: string;
  reason?: 'awaiting_response' | 'deadline_approaching' | 'deadline_passed' | 'escalation';
  role?: 'owner' | 'waiting';
  state: string;
  task: string;
}
export interface PresenceUpdatePayload {
  last_seen_at?: string | null;
  status: 'online' | 'away' | 'offline';
  user_id: string;
}
export interface ReceiptUpdatePayload {
  conversation_id: string;
  last_delivered_seq?: number | null;
  last_read_seq?: number | null;
  user_id: string;
}
/**
 * A reminder moved, on this device or another one.
 */
export interface ReminderChangedPayload {
  change: 'created' | 'updated' | 'snoozed' | 'completed' | 'cancelled' | 'paused' | 'resumed' | 'deleted';
  reminder_id: string;
}
/**
 * A reminder just came due.
 *
 * Carries enough to show a banner without a round trip — the title is the
 * whole content of a reminder — and is emitted only into the owner's own
 * room. English, like everything else about a reminder.
 */
export interface ReminderDuePayload {
  due_at: string;
  due_label: string;
  recurring: boolean;
  reminder_id: string;
  title: string;
}
/**
 * One resolved recipient, with the evidence behind it.
 *
 * ``confidence`` below the auto-send threshold means the composer must ask
 * rather than send. The per-signal breakdown is kept so a misroute can be
 * explained after the fact instead of guessed at.
 */
export interface RoutingCandidate {
  confidence: number;
  display_name: string;
  signals?: {
    [k: string]: number;
  };
  target_id: string;
  target_type: 'user' | 'group';
}
export interface RoutingSuggestionPayload {
  candidates: RoutingCandidate[];
  language: string;
  message_body: string;
  requires_confirmation: boolean;
  routing_id: string;
  transcript: string;
}
export interface TypingPayload {
  conversation_id: string;
  user_id: string;
}
export interface TypingPingPayload {
  conversation_id: string;
}
export interface VoiceTranscribedPayload {
  confidence: number;
  conversation_id: string;
  language: string;
  message_id: string;
  transcript: string;
}

/** Events the server emits, mapped to their payload type. */
export interface ServerEvents {
  'conversation:created': ConversationCreatedPayload;
  'location:ended': LocationEndedPayload;
  'location:updated': LocationUpdatedPayload;
  'message:announced': MessageAnnouncedPayload;
  'message:classified': MessageClassifiedPayload;
  'message:new': MessageNewPayload;
  'message:translated': MessageTranslatedPayload;
  'message:updated': MessageUpdatedPayload;
  'obligation:changed': ObligationChangedPayload;
  'obligation:due': ObligationDuePayload;
  'presence:update': PresenceUpdatePayload;
  'receipt:update': ReceiptUpdatePayload;
  'reminder:changed': ReminderChangedPayload;
  'reminder:due': ReminderDuePayload;
  'routing:suggestion': RoutingSuggestionPayload;
  'typing:start': TypingPayload;
  'typing:stop': TypingPayload;
  'voice:transcribed': VoiceTranscribedPayload;
}

/** Events the server accepts, mapped to their payload type. */
export interface ClientEvents {
  'conversation:join': ConversationJoinPayload;
  'message:read': MessageReadPayload;
  'message:send': MessageSendPayload;
  'typing:ping': TypingPingPayload;
}

export const SERVER_EVENTS = [
  "conversation:created",
  "location:ended",
  "location:updated",
  "message:announced",
  "message:classified",
  "message:new",
  "message:translated",
  "message:updated",
  "obligation:changed",
  "obligation:due",
  "presence:update",
  "receipt:update",
  "reminder:changed",
  "reminder:due",
  "routing:suggestion",
  "typing:start",
  "typing:stop",
  "voice:transcribed"
] as const;
export const CLIENT_EVENTS = [
  "conversation:join",
  "message:read",
  "message:send",
  "typing:ping"
] as const;

export type ServerEventName = keyof ServerEvents;
export type ClientEventName = keyof ClientEvents;
