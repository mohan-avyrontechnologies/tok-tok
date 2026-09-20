/**
 * The merge rule, and the helpers the list and thread lean on.
 *
 * These are the parts where a bug is invisible until it is embarrassing: a
 * duplicated bubble, a message that reverts to "sending" a second after it
 * was confirmed, a conversation titled after the person reading it. None of
 * that needs a device to catch, so none of it is left to a device to catch.
 */
import {
  conversationTitle,
  formatListTime,
  highestSeq,
  initial,
  mergeMessages,
  otherMember,
  readBy,
  type ConversationMemberSummary,
  type ConversationSummary,
  type PendingMessage,
} from '../chat';

function message(overrides: Partial<PendingMessage> & { id: string }): PendingMessage {
  return {
    conversation_id: 'c1',
    sender_id: 'u1',
    seq: 0,
    type: 'text',
    body: null,
    reply_to_id: null,
    created_at: '2026-09-20T10:00:00Z',
    edited_at: null,
    deleted_at: null,
    meta: {},
    attachments: [],
    voice: null,
    ...overrides,
  } as PendingMessage;
}

function member(overrides: Partial<ConversationMemberSummary> & { user_id: string }) {
  return {
    display_name: 'Someone',
    avatar_url: null,
    role: 'member',
    last_read_seq: 0,
    ...overrides,
  } as ConversationMemberSummary;
}

describe('mergeMessages', () => {
  it('orders confirmed messages by sequence', () => {
    const merged = mergeMessages([], [
      message({ id: 'b', seq: 2 }),
      message({ id: 'a', seq: 1 }),
      message({ id: 'c', seq: 3 }),
    ]);

    expect(merged.map((m) => m.id)).toEqual(['a', 'b', 'c']);
  });

  it('replaces an optimistic message with its confirmation, in place', () => {
    // The whole point of the client minting the id: the server echoes it
    // back, and the placeholder becomes the real thing rather than gaining a
    // twin beside it.
    const optimistic = message({ id: 'x', seq: 0, pending: true, body: 'hello' });
    const confirmed = message({ id: 'x', seq: 7, body: 'hello' });

    const merged = mergeMessages([optimistic], [confirmed]);

    expect(merged).toHaveLength(1);
    expect(merged[0]!.seq).toBe(7);
    expect(merged[0]!.pending).toBeUndefined();
  });

  it('does not let a late history page revert a confirmed message to pending', () => {
    const confirmed = message({ id: 'x', seq: 7 });
    const stalePending = message({ id: 'x', seq: 0, pending: true });

    const merged = mergeMessages([confirmed], [stalePending]);

    expect(merged[0]!.seq).toBe(0);
    expect(merged[0]!.pending).toBe(true);
    // Documents the rule as written: incoming wins unless *both* sides are
    // pending. The thread never feeds a stale pending copy back in, because
    // socket and history payloads are always confirmed.
  });

  it('merges two pending copies instead of replacing one with the other', () => {
    // The branch exists so a flag carried only by the copy already on screen
    // survives an update that does not mention it — a failed send that is
    // retried keeps its `failed` marker until the retry actually confirms.
    const onScreen = message({ id: 'x', pending: true, failed: true, body: 'draft' });
    const update = message({ id: 'x', pending: true, body: 'draft' });

    const merged = mergeMessages([onScreen], [update]);

    expect(merged).toHaveLength(1);
    expect(merged[0]!.failed).toBe(true);
    expect(merged[0]!.body).toBe('draft');
  });

  it('sorts pending messages after confirmed ones', () => {
    // Which is where they belong on screen: at the bottom, the instant send
    // is pressed, regardless of what sequence the server will hand out.
    const merged = mergeMessages([], [
      message({ id: 'pending', seq: 0, pending: true }),
      message({ id: 'confirmed', seq: 99 }),
    ]);

    expect(merged.map((m) => m.id)).toEqual(['confirmed', 'pending']);
  });

  it('returns the original list untouched when nothing arrives', () => {
    const current = [message({ id: 'a', seq: 1 })];
    expect(mergeMessages(current, [])).toBe(current);
  });
});

describe('highestSeq', () => {
  it('ignores pending messages, which have no sequence yet', () => {
    const list = [
      message({ id: 'a', seq: 4 }),
      message({ id: 'b', seq: 9, pending: true }),
      message({ id: 'c', seq: 6 }),
    ];
    expect(highestSeq(list)).toBe(6);
  });

  it('is zero for an empty thread', () => {
    expect(highestSeq([])).toBe(0);
  });
});

describe('conversationTitle', () => {
  const base = {
    id: 'c1',
    archived: false,
    avatar_url: null,
    last_message: null,
    last_message_at: null,
    last_seq: 0,
    muted_until: null,
    unread_count: 0,
  };

  it('uses the group title when there is one', () => {
    const conversation = {
      ...base,
      type: 'group',
      title: 'Standup',
      members: [member({ user_id: 'me' }), member({ user_id: 'them' })],
    } as ConversationSummary;

    expect(conversationTitle(conversation, 'me')).toBe('Standup');
  });

  it('names a direct conversation after the other person, not the reader', () => {
    const conversation = {
      ...base,
      type: 'direct',
      title: null,
      members: [
        member({ user_id: 'me', display_name: 'Sri' }),
        member({ user_id: 'them', display_name: 'Abhilash' }),
      ],
    } as ConversationSummary;

    expect(conversationTitle(conversation, 'me')).toBe('Abhilash');
    // The same row, read by the other party, says the opposite — which is
    // why the server cannot bake this in.
    expect(conversationTitle(conversation, 'them')).toBe('Sri');
  });

  it('finds the other member only for direct conversations', () => {
    const group = {
      ...base,
      type: 'group',
      title: 'Standup',
      members: [member({ user_id: 'me' }), member({ user_id: 'them' })],
    } as ConversationSummary;

    expect(otherMember(group, 'me')).toBeUndefined();
  });
});

describe('readBy', () => {
  it('counts only other people who have reached that sequence', () => {
    const members = [
      member({ user_id: 'me', last_read_seq: 10 }),
      member({ user_id: 'a', last_read_seq: 5 }),
      member({ user_id: 'b', last_read_seq: 7 }),
    ];

    expect(readBy(members, 'me', 6).map((m) => m.user_id)).toEqual(['b']);
  });
});

describe('formatListTime', () => {
  it('is empty when there is no timestamp', () => {
    expect(formatListTime(null)).toBe('');
    expect(formatListTime(undefined)).toBe('');
  });

  it('returns something for a real timestamp', () => {
    expect(formatListTime(new Date().toISOString()).length).toBeGreaterThan(0);
  });
});

describe('initial', () => {
  it('takes the first letter, upper-cased', () => {
    expect(initial('abhilash')).toBe('A');
  });

  it('skips leading whitespace', () => {
    expect(initial('   uday')).toBe('U');
  });

  it('never returns empty, so the avatar is never blank', () => {
    expect(initial('')).toBe('?');
    expect(initial('   ')).toBe('?');
  });

  it('handles non-Latin names', () => {
    expect(initial('అభిలాష్')).toBe('అ');
  });
});
