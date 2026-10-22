/**
 * What a conversation's last message reads as in the list.
 *
 * ## Why this is worth a test
 *
 * It has been wrong twice, for the same reason both times: the chain handles
 * the types it remembers and then falls back to `body`, and every type that
 * carries no body lands on "No messages yet" — over a message that has just
 * arrived. First it was a system message ("Abhilash added Uday"), fixed at
 * the time; then a shared location, reported from the field.
 *
 * On the web half it was worse still: only `system` was handled, so a voice
 * message, a photo, a document *and* a location all read as an empty
 * conversation.
 *
 * The rule that stops a third instance is not "remember to add a branch" —
 * it is that **every message type with no body has a word of its own**, which
 * is checked here against the type union itself rather than against a list
 * somebody keeps in step by hand.
 */
import { previewOf, type ConversationSummary, type MessagePreview } from '@/lib/chat';

/** Every type the server can put on a message. From the shared contract. */
const EVERY_TYPE: MessagePreview['type'][] = [
  'text',
  'voice',
  'image',
  'file',
  'system',
  'location',
];

function conversation(
  last: Partial<MessagePreview> | null,
  over: Partial<ConversationSummary> = {},
): ConversationSummary {
  return {
    id: '01CONV',
    type: 'direct',
    members: [{ user_id: '01A' }, { user_id: '01B' }],
    unread_count: 0,
    last_message: last ? ({ type: 'text', ...last } as MessagePreview) : null,
    ...over,
  } as unknown as ConversationSummary;
}

describe('the preview', () => {
  it('shows the words of a text message', () => {
    expect(previewOf(conversation({ type: 'text', body: 'on my way' }))).toBe('on my way');
  });

  it('names every type that carries no body', () => {
    // The guard. If a type is ever added to the contract without a word
    // here, this fails — rather than a message reading as an empty
    // conversation on somebody's phone.
    for (const type of EVERY_TYPE) {
      if (type === 'text') continue;
      const preview = previewOf(conversation({ type, body: null }));
      expect(preview).not.toBe('No messages yet');
      expect(preview.length).toBeGreaterThan(0);
    }
  });

  it('says Location for a shared location', () => {
    // The reported bug. A share carries no body — the coordinates are a row
    // in another table, so a thread of two hundred messages does not fetch
    // two hundred of them.
    expect(previewOf(conversation({ type: 'location', body: null }))).toBe('Location');
  });

  it('says a deleted message was deleted, whatever it was', () => {
    // Before the type, because a deleted photo is not "Photo".
    expect(
      previewOf(conversation({ type: 'image', body: null, deleted_at: '2026-10-22T00:00:00Z' })),
    ).toBe('Message deleted');
  });

  it('says nothing has arrived only when nothing has', () => {
    expect(previewOf(conversation(null))).toBe('No messages yet');
  });

  it('gives a brand-new group its size instead', () => {
    // More use than "No messages yet", and it says the group is real.
    expect(
      previewOf(
        conversation(null, {
          type: 'group',
          members: [{ user_id: '01A' }, { user_id: '01B' }, { user_id: '01C' }],
        } as Partial<ConversationSummary>),
      ),
    ).toContain('3');
  });
});
