/**
 * What the timeline says happened.
 *
 * Worth a suite because a system message has no body — the server writes
 * `body: null` and puts everything in `meta` — so every mistake here shows up
 * as a blank line in the conversation rather than as an error. Before this
 * renderer existed, Android drew exactly that: an empty bubble where "Abhilash
 * added Uday" belonged.
 *
 * The event names are the contract with `SystemEvent` in
 * `modules/conversations/system_events.py`. All eight are covered on purpose: a
 * missing case returns '' and draws nothing, which is indistinguishable from
 * the event not having happened.
 */

import { renderSystemMessage } from '../system-messages';

const NAMES: Record<string, string> = {
  u1: 'Abhilash',
  u2: 'Uday',
  u3: 'Sri',
};

const name = (id: string | undefined) => NAMES[id ?? ''] ?? 'Someone';

function event(meta: Record<string, unknown>) {
  return { meta } as Parameters<typeof renderSystemMessage>[0];
}

function render(meta: Record<string, unknown>, language = 'en-IN') {
  return renderSystemMessage(event(meta), name, language);
}

describe('each event the server can write', () => {
  it('group_created', () => {
    expect(render({ event: 'group_created', actor_id: 'u1', title: 'Payments' })).toBe(
      'Abhilash created “Payments”',
    );
  });

  it('members_added', () => {
    expect(render({ event: 'members_added', actor_id: 'u1', target_ids: ['u2'] })).toBe(
      'Abhilash added Uday',
    );
  });

  it('member_removed', () => {
    expect(render({ event: 'member_removed', actor_id: 'u1', target_ids: ['u2'] })).toBe(
      'Abhilash removed Uday',
    );
  });

  it('member_left', () => {
    expect(render({ event: 'member_left', actor_id: 'u2' })).toBe('Uday left');
  });

  it('member_joined_via_invite', () => {
    expect(render({ event: 'member_joined_via_invite', actor_id: 'u3' })).toBe(
      'Sri joined by invite link',
    );
  });

  it('role_changed to admin', () => {
    expect(
      render({ event: 'role_changed', actor_id: 'u1', target_ids: ['u2'], role: 'admin' }),
    ).toBe('Abhilash made Uday an admin');
  });

  it('role_changed back to member', () => {
    expect(
      render({ event: 'role_changed', actor_id: 'u1', target_ids: ['u2'], role: 'member' }),
    ).toBe('Abhilash removed Uday as admin');
  });

  it('ownership_transferred by a person', () => {
    expect(render({ event: 'ownership_transferred', actor_id: 'u1', target_ids: ['u2'] })).toBe(
      'Abhilash made Uday the owner',
    );
  });

  it('ownership_transferred by nobody, when the owner walked away', () => {
    // `payload()` omits actor_id when the server acted on its own, so there is
    // no one to name — saying "Someone made Uday the owner" would invent an
    // actor who does not exist.
    expect(render({ event: 'ownership_transferred', target_ids: ['u2'] })).toBe(
      'Uday is now the owner',
    );
  });

  it('title_changed', () => {
    expect(render({ event: 'title_changed', actor_id: 'u1', title: 'Payments v2' })).toBe(
      'Abhilash renamed the group to “Payments v2”',
    );
  });
});

describe('lists of people', () => {
  it('names one person plainly', () => {
    expect(render({ event: 'members_added', actor_id: 'u1', target_ids: ['u2'] })).toBe(
      'Abhilash added Uday',
    );
  });

  it('joins two with "and"', () => {
    expect(render({ event: 'members_added', actor_id: 'u1', target_ids: ['u2', 'u3'] })).toBe(
      'Abhilash added Uday and Sri',
    );
  });

  it('uses commas before the last "and"', () => {
    expect(
      render({ event: 'members_added', actor_id: 'u1', target_ids: ['u2', 'u3', 'u1'] }),
    ).toBe('Abhilash added Uday, Sri and Abhilash');
  });
});

describe('unknown input', () => {
  it('draws nothing for an event this build does not know', () => {
    // A newer server adding a ninth event must not put a raw identifier on
    // somebody's screen.
    expect(render({ event: 'group_archived_by_aliens', actor_id: 'u1' })).toBe('');
  });

  it('draws nothing when meta has no event at all', () => {
    expect(render({})).toBe('');
  });

  it('survives meta being null', () => {
    expect(renderSystemMessage({ meta: null } as never, name, 'en-IN')).toBe('');
  });

  it('falls back to a sayable name for somebody no longer in the group', () => {
    // A member who was removed is gone from `conversation.members`, so their id
    // resolves to nothing — but the message about their removal remains.
    expect(render({ event: 'member_removed', actor_id: 'u1', target_ids: ['gone'] })).toBe(
      'Abhilash removed Someone',
    );
  });
});

describe('the reader’s language', () => {
  it('renders in Hindi', () => {
    expect(render({ event: 'member_left', actor_id: 'u2' }, 'hi-IN')).toBe('Uday ने समूह छोड़ा');
  });

  it('renders in Telugu', () => {
    expect(render({ event: 'member_left', actor_id: 'u2' }, 'te-IN')).toBe(
      'Uday సమూహం నుండి వెళ్లారు',
    );
  });

  it('joins Hindi lists with और, not "and"', () => {
    // The joining word is part of the catalogue for exactly this reason.
    expect(
      render({ event: 'members_added', actor_id: 'u1', target_ids: ['u2', 'u3'] }, 'hi-IN'),
    ).toBe('Abhilash ने Uday और Sri को जोड़ा');
  });

  it('falls back to English for a language it has no table for', () => {
    expect(render({ event: 'member_left', actor_id: 'u2' }, 'ta-IN')).toBe('Uday left');
  });
});
