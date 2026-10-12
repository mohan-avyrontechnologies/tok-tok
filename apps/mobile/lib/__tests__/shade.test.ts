/**
 * Which notifications a chat being opened makes false.
 *
 * Notifications used to arrive and stay. Opening the chat, reading every
 * message in it and closing the app left the line in the shade still
 * claiming there was something new, and the only way to clear it was to
 * swipe it away by hand — so the shade filled with conversations that had
 * already been read, which is the state in which a notification stops
 * meaning anything at all.
 *
 * The filter is separated from the dismissing because its two failure modes
 * are both silent and very unequal. Too narrow and the shade keeps filling,
 * which is the complaint. Too wide and the app quietly dismisses somebody's
 * eleven o'clock reminder when they open a chat at ten — which would be
 * blamed on the alarm, on Doze, on the phone, on anything but the screen
 * they happened to open first.
 */

import { readByOpening, type Presented } from '../shade';

const THREAD = 'conv-1';

function notification(
  identifier: string,
  data: Record<string, unknown> | null,
): Presented {
  return { request: { identifier, content: { data } } };
}

const FROM_THIS_CHAT = notification('n1', {
  type: 'message',
  conversation_id: THREAD,
  message_id: 'm1',
});

const FROM_ANOTHER_CHAT = notification('n2', {
  type: 'message',
  conversation_id: 'conv-2',
  message_id: 'm2',
});

describe('opening a chat', () => {
  it('clears the notification about it', () => {
    expect(readByOpening(THREAD, [FROM_THIS_CHAT])).toEqual(['n1']);
  });

  it('clears every notification about it', () => {
    // Android collapses message pushes by conversation tag, so this is
    // usually one — but a phone that was offline, or a build before the tag
    // existed, can hold several.
    const earlier = notification('n0', {
      type: 'message',
      conversation_id: THREAD,
      message_id: 'm0',
    });
    expect(readByOpening(THREAD, [earlier, FROM_THIS_CHAT])).toEqual(['n0', 'n1']);
  });

  it('leaves other conversations alone', () => {
    // The whole reason this matches on the payload: somebody reading one
    // chat has not read the other three, and clearing all of them would
    // lose messages rather than tidy the shade.
    expect(readByOpening(THREAD, [FROM_THIS_CHAT, FROM_ANOTHER_CHAT])).toEqual(['n1']);
  });

  it('clears nothing when the shade is empty', () => {
    expect(readByOpening(THREAD, [])).toEqual([]);
  });
});

describe('what a chat has no business dismissing', () => {
  it('leaves a reminder ringing in the shade', () => {
    // A reminder is a moment somebody asked to be interrupted at. It has not
    // stopped being that because they opened a chat, and this is the
    // expensive direction to be wrong in: the alarm fired, did its job, and
    // the app threw the evidence away.
    const reminder = notification('r1', {
      type: 'reminder',
      reminder_id: 'rem-1',
      conversation_id: THREAD,
    });
    expect(readByOpening(THREAD, [reminder])).toEqual([]);
  });

  it('leaves a commitment nudge alone', () => {
    const nudge = notification('o1', { type: 'obligation', obligation_id: 'ob-1' });
    expect(readByOpening(THREAD, [nudge])).toEqual([]);
  });

  it('ignores a notification with no payload at all', () => {
    // Anything not sent by this app — and `data` is genuinely absent on some
    // platforms rather than empty.
    expect(readByOpening(THREAD, [notification('x', null)])).toEqual([]);
    expect(readByOpening(THREAD, [notification('x', {})])).toEqual([]);
  });

  it('ignores a message notification for no conversation', () => {
    expect(readByOpening(THREAD, [notification('x', { type: 'message' })])).toEqual([]);
  });
});

describe('what cannot be dismissed', () => {
  it('skips a notification with no identifier', () => {
    // Dismissal is by identifier, and passing an empty one to the native
    // module is not a no-op — it is a dismissal of something else.
    const anonymous = notification('', { type: 'message', conversation_id: THREAD });
    expect(readByOpening(THREAD, [anonymous])).toEqual([]);
  });

  it('does nothing without a conversation to match', () => {
    // The route parameter is briefly undefined on the way in. Treating that
    // as "match everything" would clear the whole shade on the way into a
    // thread.
    expect(readByOpening('', [FROM_THIS_CHAT, FROM_ANOTHER_CHAT])).toEqual([]);
  });
});
