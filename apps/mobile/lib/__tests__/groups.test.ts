/**
 * The group rules, checked against the server's.
 *
 * Each case here corresponds to a branch in `core/permissions.py`. The point is
 * not that the client enforces anything — it cannot, and the server refuses
 * regardless — but that the screen never offers an action that would come back
 * 403 after somebody had already chosen it.
 *
 * The cases that matter most are the refusals, because a wrongly-permitted
 * action is visible (an error) while a wrongly-forbidden one is silent (a
 * button that simply is not there).
 */

import {
  MAX_TITLE_LENGTH,
  canChangeRole,
  canDeleteGroup,
  canManage,
  canRemove,
  parseEmails,
  roleLabel,
  roleOf,
  sortMembers,
  titleProblem,
  type Role,
} from '../groups';

const ME = 'me';

function member(user_id: string, role: Role = 'member') {
  return { user_id, role };
}

describe('roleOf', () => {
  it('finds the viewer’s role', () => {
    expect(roleOf([member('other', 'owner'), member(ME, 'admin')], ME)).toBe('admin');
  });

  it('assumes the least authority for somebody not listed', () => {
    // Being absent from the member list must never read as owner.
    expect(roleOf([member('other', 'owner')], ME)).toBe('member');
  });
});

describe('canManage — rename, add, invite', () => {
  it.each([
    ['owner', true],
    ['admin', true],
    ['member', false],
  ] as const)('%s → %s', (role, allowed) => {
    expect(canManage(role)).toBe(allowed);
  });
});

describe('canRemove', () => {
  it('always lets you leave, whatever your role', () => {
    // Nobody is trapped in a group. The owner may leave too — the server
    // passes ownership on rather than refusing.
    for (const role of ['owner', 'admin', 'member'] as const) {
      expect(canRemove(role, member(ME, role), ME)).toBe(true);
    }
  });

  it('lets an owner remove an admin', () => {
    expect(canRemove('owner', member('them', 'admin'), ME)).toBe(true);
  });

  it('lets an admin remove a member', () => {
    expect(canRemove('admin', member('them'), ME)).toBe(true);
  });

  it('refuses one admin removing another', () => {
    // Equal rank is refused on purpose: two admins who can each remove the
    // other turn a disagreement into a race.
    expect(canRemove('admin', member('them', 'admin'), ME)).toBe(false);
  });

  it('refuses an admin removing the owner', () => {
    // That would leave the group with nobody able to manage it.
    expect(canRemove('admin', member('them', 'owner'), ME)).toBe(false);
  });

  it('refuses a plain member removing anybody else', () => {
    expect(canRemove('member', member('them'), ME)).toBe(false);
  });
});

describe('canChangeRole', () => {
  it('lets the owner promote a member', () => {
    expect(canChangeRole('owner', member('them'), ME)).toBe(true);
  });

  it('lets the owner demote an admin', () => {
    expect(canChangeRole('owner', member('them', 'admin'), ME)).toBe(true);
  });

  it('refuses an admin handing out roles', () => {
    // Otherwise admins multiply without the owner's involvement.
    expect(canChangeRole('admin', member('them'), ME)).toBe(false);
  });

  it('refuses a member handing out roles', () => {
    expect(canChangeRole('member', member('them'), ME)).toBe(false);
  });

  it('refuses the owner changing their own role', () => {
    // Stepping down is a transfer of ownership, which is its own action.
    expect(canChangeRole('owner', member(ME, 'owner'), ME)).toBe(false);
  });

  it('refuses touching another owner’s role', () => {
    // Ownership moves by transfer, never by assignment.
    expect(canChangeRole('owner', member('them', 'owner'), ME)).toBe(false);
  });
});

describe('canDeleteGroup', () => {
  it.each([
    ['owner', true],
    ['admin', false],
    ['member', false],
  ] as const)('%s → %s', (role, allowed) => {
    expect(canDeleteGroup(role)).toBe(allowed);
  });
});

describe('sortMembers', () => {
  const people = [
    { user_id: 'c', role: 'member' as Role, display_name: 'Charlie' },
    { user_id: 'a', role: 'member' as Role, display_name: 'Alice' },
    { user_id: 'o', role: 'owner' as Role, display_name: 'Zoya' },
    { user_id: 'd', role: 'admin' as Role, display_name: 'Dev' },
  ];

  it('puts authority first, then sorts by name', () => {
    expect(sortMembers(people).map((m) => m.display_name)).toEqual([
      'Zoya',
      'Dev',
      'Alice',
      'Charlie',
    ]);
  });

  it('does not mutate what it was given', () => {
    // The array belongs to conversation state; sorting it in place would
    // reorder what a render is reading from.
    const original = people.map((m) => m.display_name);
    sortMembers(people);
    expect(people.map((m) => m.display_name)).toEqual(original);
  });
});

describe('roleLabel', () => {
  it('badges authority and leaves members alone', () => {
    expect(roleLabel('owner')).toBe('Owner');
    expect(roleLabel('admin')).toBe('Admin');
    // Most people are members; a badge on everybody is no badge at all.
    expect(roleLabel('member')).toBeNull();
  });
});

describe('parseEmails', () => {
  it('splits on commas', () => {
    expect(parseEmails('a@x.com, b@x.com')).toEqual(['a@x.com', 'b@x.com']);
  });

  it('splits on spaces and newlines too', () => {
    // A phone keyboard makes a comma awkward, and pasted addresses arrive with
    // whatever the other app used.
    expect(parseEmails('a@x.com b@x.com\nc@x.com;d@x.com')).toEqual([
      'a@x.com',
      'b@x.com',
      'c@x.com',
      'd@x.com',
    ]);
  });

  it('lower-cases, because an address is not case-sensitive', () => {
    expect(parseEmails('Abhilash@Example.COM')).toEqual(['abhilash@example.com']);
  });

  it('counts the same person once', () => {
    expect(parseEmails('a@x.com, A@X.com')).toEqual(['a@x.com']);
  });

  it('returns nothing for nothing', () => {
    expect(parseEmails('   ,, \n ')).toEqual([]);
  });
});

describe('titleProblem', () => {
  it('accepts an ordinary name', () => {
    expect(titleProblem('Payments')).toBeNull();
  });

  it('rejects an empty name, as the server does', () => {
    expect(titleProblem('   ')).toBe('A group needs a name.');
  });

  it('rejects a name past the server’s limit', () => {
    expect(titleProblem('x'.repeat(MAX_TITLE_LENGTH + 1))).toContain(String(MAX_TITLE_LENGTH));
  });

  it('accepts a name exactly at the limit', () => {
    // Off-by-one here would refuse something the server accepts, which is the
    // silent kind of wrong.
    expect(titleProblem('x'.repeat(MAX_TITLE_LENGTH))).toBeNull();
  });
});
