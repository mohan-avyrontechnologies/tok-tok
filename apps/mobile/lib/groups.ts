/**
 * Who may do what to a group.
 *
 * Every rule here is a copy of one in `services/api/toktok/core/permissions.py`.
 * The server is the authority — it refuses regardless of what this file says —
 * and these exist so the screen does not *offer* an action the server will
 * reject. That distinction is the whole value: a Promote button that returns
 * 403 is worse than no Promote button, because the person has already decided
 * to press it by the time they find out.
 *
 * Pure, and tested against the server's rules one by one. When the server's
 * rules change, these tests are what fail.
 */

/** The three roles, exactly as `ConversationRole` spells them. */
export type Role = 'owner' | 'admin' | 'member';

/** Mirrors `_CONVERSATION_RANK`. */
const RANK: Record<Role, number> = { member: 0, admin: 1, owner: 2 };

/** A group holds at most this many people — `MAX_GROUP_MEMBERS`. */
export const MAX_GROUP_MEMBERS = 256;

/** A group name is at most this long — `MAX_TITLE_LENGTH`. */
export const MAX_TITLE_LENGTH = 160;

/** Only what these decisions depend on, so tests need not build a whole member. */
export interface Ranked {
  user_id: string;
  role: Role;
}

/** The viewer's own role, or 'member' if they are somehow not listed. */
export function roleOf(members: readonly Ranked[], viewerId: string): Role {
  return members.find((m) => m.user_id === viewerId)?.role ?? 'member';
}

/**
 * Renaming, adding people, and handing out invite links.
 *
 * One predicate for three actions because the server uses one — `can_rename`,
 * `can_add_members` and `can_create_invite` all delegate to
 * `can_manage_members`. Keeping them fused here means they cannot drift apart
 * on this side while staying fused on that one.
 */
export function canManage(role: Role): boolean {
  return RANK[role] >= RANK.admin;
}

/**
 * Whether the viewer may remove this person.
 *
 * Leaving is always allowed: nobody is trapped in a group, including the owner
 * — the server passes ownership on rather than refusing. Otherwise the actor
 * must outrank the target *strictly*. Equal rank is refused deliberately, and
 * the server says why: two admins who can each remove the other turn a
 * disagreement into a race.
 */
export function canRemove(viewerRole: Role, target: Ranked, viewerId: string): boolean {
  if (target.user_id === viewerId) return true;
  if (!canManage(viewerRole)) return false;
  return RANK[viewerRole] > RANK[target.role];
}

/**
 * Whether the viewer may promote or demote this person.
 *
 * Only the owner, never themselves, and never to or from owner — ownership
 * moves by transfer, which is a separate endpoint precisely so it cannot happen
 * by accident. An admin promoting another admin would let admins multiply
 * without the owner's involvement.
 */
export function canChangeRole(viewerRole: Role, target: Ranked, viewerId: string): boolean {
  if (viewerRole !== 'owner') return false;
  if (target.user_id === viewerId) return false;
  return target.role !== 'owner';
}

/** Deleting the whole group, and handing it over — both owner-only. */
export function canDeleteGroup(role: Role): boolean {
  return role === 'owner';
}

/**
 * Members in the order a person expects to read them: authority first, then
 * alphabetical. Sorted on a copy — the array belongs to the conversation state,
 * and sorting it in place would mutate what a render is reading from.
 */
export function sortMembers<T extends Ranked & { display_name: string }>(
  members: readonly T[],
): T[] {
  return [...members].sort(
    (a, b) => RANK[b.role] - RANK[a.role] || a.display_name.localeCompare(b.display_name),
  );
}

/** The badge beside a name. Members get none — most people are members. */
export function roleLabel(role: Role): string | null {
  if (role === 'owner') return 'Owner';
  if (role === 'admin') return 'Admin';
  return null;
}

/**
 * Split a typed list of email addresses.
 *
 * Commas, spaces and newlines all separate, because a phone keyboard makes a
 * comma awkward and somebody pasting addresses from an email client will bring
 * whatever that client used. Lower-cased and de-duplicated, so adding the same
 * person twice is one person.
 */
export function parseEmails(input: string): string[] {
  const seen = new Set<string>();
  for (const piece of input.split(/[,;\s]+/)) {
    const email = piece.trim().toLowerCase();
    if (email) seen.add(email);
  }
  return [...seen];
}

/** Whether a group name is acceptable before the request is worth making. */
export function titleProblem(title: string): string | null {
  const trimmed = title.trim();
  if (!trimmed) return 'A group needs a name.';
  if (trimmed.length > MAX_TITLE_LENGTH) {
    return `Group names are limited to ${MAX_TITLE_LENGTH} characters.`;
  }
  return null;
}
