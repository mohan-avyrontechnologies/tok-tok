/**
 * Which messages you may correct or withdraw, and what an edit means.
 *
 * The rendering is not under test — this suite is logic-only by design, see
 * `jest.config.js`. What is worth pinning is the predicate that decides whether
 * the long-press offers anything at all, because every way of getting it wrong
 * is silent:
 *
 * - offering Edit on a pending bubble sends a PATCH for an id the server has
 *   never seen;
 * - offering it on somebody else's message produces a 403 the person cannot
 *   act on, after they already chose "Edit";
 * - offering it on a deleted one asks the server to un-delete, which the state
 *   does not support;
 * - offering it on an image with a caption produces a 422, because the server
 *   edits text messages and nothing else;
 * - *not* offering it on a perfectly ordinary message you sent is the feature
 *   silently not existing, which is how it was for three phases.
 *
 * Extracted rather than tested through the screen, so the rule has one
 * definition that both the bubble and this file read.
 */

import { canRevise, isNoOpEdit } from '../message-revision';

type Revisable = Parameters<typeof canRevise>[0];

function message(overrides: Partial<Revisable> = {}): Revisable {
  return {
    type: 'text',
    body: 'Standup moved to ten',
    deleted_at: null,
    pending: false,
    failed: false,
    ...overrides,
  };
}

describe('canRevise', () => {
  it('allows your own sent text', () => {
    expect(canRevise(message(), true)).toBe(true);
  });

  it('refuses a message somebody else sent', () => {
    // The server would 403, and finding that out after choosing Edit is worse
    // than never being offered it.
    expect(canRevise(message(), false)).toBe(false);
  });

  it('refuses a message that is still sending', () => {
    // The id in a pending bubble is client-minted and the server has not seen
    // it yet, so a PATCH would 404.
    expect(canRevise(message({ pending: true }), true)).toBe(false);
  });

  it('refuses a message that failed to send', () => {
    // It has its own Retry, and there is nothing on the server to edit.
    expect(canRevise(message({ failed: true }), true)).toBe(false);
  });

  it('refuses a message already deleted', () => {
    expect(canRevise(message({ deleted_at: '2026-10-08T10:00:00Z' }), true)).toBe(false);
  });

  it.each(['image', 'file', 'voice', 'system'])(
    'refuses a %s message even when it has a caption',
    (type) => {
      // `MessageService.edit` refuses anything but text, so offering Edit here
      // would be a 422 arriving after the person had already chosen it.
      expect(canRevise(message({ type }), true)).toBe(false);
    },
  );

  it.each([
    ['null', null],
    ['empty', ''],
    ['whitespace', '   '],
  ])('refuses a message whose body is %s', (_label, body) => {
    // Nothing in words to correct, and an edit to nothing would be a deletion.
    expect(canRevise(message({ body }), true)).toBe(false);
  });
});

describe('isNoOpEdit', () => {
  it('treats unchanged text as nothing to do', () => {
    // The server would accept it and stamp `edited_at`, putting "edited" on a
    // message nobody edited.
    expect(isNoOpEdit('Standup moved to ten', 'Standup moved to ten')).toBe(true);
  });

  it('ignores surrounding whitespace on either side', () => {
    expect(isNoOpEdit('  Standup moved to ten  ', 'Standup moved to ten')).toBe(true);
  });

  it('treats a real change as a real change', () => {
    expect(isNoOpEdit('Standup moved to eleven', 'Standup moved to ten')).toBe(false);
  });

  it('treats an emptied message as a no-op rather than a deletion', () => {
    // Deleting is a separate, confirmed action. An edit that silently became
    // one would be the most surprising thing in the feature.
    expect(isNoOpEdit('   ', 'Standup moved to ten')).toBe(true);
  });
});
