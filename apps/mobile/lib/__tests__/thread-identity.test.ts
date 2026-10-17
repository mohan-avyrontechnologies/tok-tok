/**
 * Open A, open B, see B — and nothing of A's.
 *
 * ## The bug this exists for
 *
 * Three chats showed the same conversation. Hari, Manoj and Uday all
 * displayed Hari's eighty-seven messages, down to the same timestamps, while
 * the chat list showed three correct previews beside them. The read ticks
 * differed per chat, which was the clue: the conversation *summary* was
 * being replaced wholesale on every open, and only the message list was not.
 *
 * The cause was that the thread screen is a route in the tab navigator, so
 * it is never remounted. Opening another chat changes one param on a
 * component instance that keeps every piece of its state — and `load()`
 * merged each page into the array it already held. The busiest conversation
 * therefore dominated every thread it was opened before.
 *
 * ## Why the test is here and not around a render
 *
 * The rule is a pure function of (held state, which conversation, incoming
 * page), so it is tested as one. Rendering the screen would exercise expo
 * router's navigator, three sockets and an audio player to assert something
 * decided by six lines.
 *
 * What it does *not* catch is the screen forgetting to call these — so the
 * last test here pins the two places the screen reads from, which is the
 * part a careless edit would undo.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import {
  mergeMessages,
  nothingLoaded,
  shownFor,
  writeLoaded,
  type Loaded,
  type PendingMessage,
} from '@/lib/chat';

const HARI = '01HARICONVERSATION00000000';
const UDAY = '01UDAYCONVERSATION00000000';

function message(id: string, seq: number, body: string): PendingMessage {
  return {
    id,
    conversation_id: '',
    sender_id: '01SENDER0000000000000000',
    seq,
    body,
    type: 'text',
    created_at: `2026-10-17T08:0${seq}:00Z`,
  } as unknown as PendingMessage;
}

const HARI_PAGE = [
  message('01M1', 85, 'how are you'),
  message('01M2', 86, 'urgent meeting'),
  message('01M3', 87, 'C'),
];

const UDAY_PAGE = [message('01M9', 7, 'attend the meeting as soon as possible.')];

/** What `load()` does with a page, as the screen does it. */
function page(state: Loaded, forId: string, incoming: PendingMessage[]): Loaded {
  return writeLoaded(state, forId, (base) => ({
    messages: mergeMessages(base.messages, incoming),
    hasMore: false,
  }));
}

describe('opening a second conversation', () => {
  it('shows only the second one’s messages', () => {
    let state = nothingLoaded(HARI);
    state = page(state, HARI, HARI_PAGE);

    // The navigation. Nothing unmounts; only the id changes.
    state = page(state, UDAY, UDAY_PAGE);

    const visible = shownFor(state, UDAY).messages.map((m) => m.body);
    expect(visible).toEqual(['attend the meeting as soon as possible.']);
    expect(visible).not.toContain('C');
    expect(visible).not.toContain('urgent meeting');
  });

  it('shows nothing at all before the page arrives', () => {
    // The frame that used to show the wrong chat. Derived from the tag
    // rather than cleared in an effect, because an effect runs after the
    // render — and one frame of somebody else's conversation is long enough
    // to read, which is how this was reported.
    const state = page(nothingLoaded(HARI), HARI, HARI_PAGE);

    const immediately = shownFor(state, UDAY);

    expect(immediately.messages).toEqual([]);
    expect(immediately.conversation).toBeNull();
    expect(immediately.hasMore).toBe(false);
    expect(immediately.for).toBe(UDAY);
  });

  it('does not mix the two even when ids would sort together', () => {
    // `mergeMessages` keys on message id and sorts on seq, both of which are
    // per conversation — so merging two conversations does not look wrong to
    // it. Nothing about the merge rule could have caught this; the tag is
    // the only thing that can.
    let state = page(nothingLoaded(HARI), HARI, HARI_PAGE);
    state = page(state, UDAY, UDAY_PAGE);

    expect(state.for).toBe(UDAY);
    expect(state.messages).toHaveLength(1);
  });

  it('keeps the first one’s messages when it is reopened', () => {
    // Reopening refetches: the point is that it does not *resume* with a
    // stale array. A fresh page for Hari arrives into empty, not into
    // Uday's.
    let state = page(nothingLoaded(HARI), HARI, HARI_PAGE);
    state = page(state, UDAY, UDAY_PAGE);
    state = page(state, HARI, HARI_PAGE);

    expect(shownFor(state, HARI).messages.map((m) => m.body)).toEqual([
      'how are you',
      'urgent meeting',
      'C',
    ]);
  });
});

describe('a live message', () => {
  it('reaches the conversation it belongs to', () => {
    let state = page(nothingLoaded(HARI), HARI, HARI_PAGE);
    state = page(state, UDAY, UDAY_PAGE);

    state = writeLoaded(state, UDAY, (base) => ({
      messages: mergeMessages(base.messages, [message('01MA', 8, 'on my way')]),
    }));

    expect(shownFor(state, UDAY).messages).toHaveLength(2);
  });

  it('for a chat that is no longer held starts that chat fresh', () => {
    // Not merged into whatever is held. A socket event for Hari arriving
    // while Uday is open must not resurrect Hari's page under Uday's tag —
    // and when Hari is reopened, the full page is refetched anyway.
    let state = page(nothingLoaded(UDAY), UDAY, UDAY_PAGE);

    state = writeLoaded(state, HARI, (base) => ({
      messages: mergeMessages(base.messages, [message('01MB', 88, 'still here?')]),
    }));

    expect(state.for).toBe(HARI);
    expect(state.messages.map((m) => m.body)).toEqual(['still here?']);
    expect(shownFor(state, UDAY).messages).toEqual([]);
  });
});

describe('the screen uses the rule', () => {
  const source = readFileSync(
    join(__dirname, '..', '..', 'app', '(app)', 'thread', '[id].tsx'),
    'utf-8',
  );

  it('renders from the tagged view rather than from raw state', () => {
    // `const { conversation, messages, hasMore } = shownFor(loaded, id)` is
    // the whole fix. A later edit that goes back to reading `loaded`
    // directly puts the bug back, and nothing else in this file would fail.
    expect(source).toContain('const shown = shownFor(loaded, id)');
    expect(source).toContain('const { conversation, messages, hasMore } = shown');
  });

  it('refuses to write to a conversation that has been left', () => {
    expect(source).toContain('if (forId !== live.current) return prev');
  });

  it('holds no second copy of the message list', () => {
    // The state is one tagged object. A `useState<PendingMessage[]>` here
    // would be an untagged list again, by definition.
    expect(source).not.toContain('useState<PendingMessage[]>');
  });
});
