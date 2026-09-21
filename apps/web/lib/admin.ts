/**
 * The admin dashboard's data layer.
 *
 * Thin on purpose. Every decision — who may do what, whether a role may be
 * granted, whether the last administrator may be demoted — is made by the
 * server, and this file only carries answers back and forth. Nothing here is
 * a permission check; hiding a button is presentation, and the request it
 * would have made is refused on its own merits.
 */

import type { components } from '@toktok/api-client';

import { api, errorMessage } from './api';

export type AdminUser = components['schemas']['AdminUser'];
export type AdminGroup = components['schemas']['AdminGroup'];
export type AdminGroupMember = components['schemas']['AdminGroupMember'];
export type AdminStats = components['schemas']['AdminStats'];
export type TemporaryPassword = components['schemas']['TemporaryPassword'];
export type ResetLink = components['schemas']['ResetLink'];

export interface UserFilters {
  search?: string;
  role?: string;
  department?: string;
  is_active?: boolean;
}

/** Roles the dashboard offers, ordered as the org chart reads rather than alphabetically. */
export const ROLE_LABELS: Record<string, string> = {
  employee: 'Employee',
  developer: 'Developer',
  hr: 'HR',
  manager: 'Manager',
  admin: 'Admin',
  super_admin: 'Super admin',
  user: 'Unassigned',
};

export function roleLabel(role: string): string {
  return ROLE_LABELS[role] ?? role;
}

/** Roles that carry authority — shown with emphasis so they stand out in a list. */
export function isPrivileged(role: string): boolean {
  return role === 'admin' || role === 'super_admin';
}

function unwrap<T>(result: { data?: T; error?: unknown }, fallback: string): T {
  if (result.error || result.data === undefined) {
    throw new Error(errorMessage(result.error, fallback));
  }
  return result.data;
}

// --- people ----------------------------------------------------------------
export async function listUsers(
  filters: UserFilters,
  page: { limit: number; offset: number },
): Promise<{ users: AdminUser[]; total: number }> {
  const result = await api.GET('/v1/admin/users', {
    params: {
      query: {
        // Empty strings would filter on "", which matches nothing — the
        // absent case has to stay absent.
        search: filters.search?.trim() || undefined,
        role: filters.role || undefined,
        department: filters.department || undefined,
        is_active: filters.is_active,
        limit: page.limit,
        offset: page.offset,
      },
    },
  });
  const data = unwrap(result, 'Could not load users.');
  return { users: data.users as AdminUser[], total: data.total };
}

export async function getUser(userId: string): Promise<AdminUser> {
  return unwrap(
    await api.GET('/v1/admin/users/{user_id}', { params: { path: { user_id: userId } } }),
    'Could not load that user.',
  ) as AdminUser;
}

export async function updateUser(
  userId: string,
  changes: {
    display_name?: string;
    email?: string;
    phone?: string | null;
    role?: string;
    department?: string | null;
    is_active?: boolean;
  },
): Promise<AdminUser> {
  return unwrap(
    await api.PATCH('/v1/admin/users/{user_id}', {
      params: { path: { user_id: userId } },
      body: changes as never,
    }),
    'Could not save that change.',
  ) as AdminUser;
}

// --- getting somebody back in ----------------------------------------------
/**
 * Mint a single-use link for somebody to choose their own password.
 *
 * The one to reach for. The person picks the password themselves, so it is
 * never spoken aloud and never sits in a chat log. The raw token comes back
 * once, in this response — the server stores only a hash.
 */
export async function createResetLink(userId: string): Promise<ResetLink> {
  return unwrap(
    await api.POST('/v1/admin/users/{user_id}/reset-link', {
      params: { path: { user_id: userId } },
    }),
    'Could not create a reset link.',
  ) as ResetLink;
}

/**
 * Replace somebody's password with one you can read down a phone line.
 *
 * For when the link cannot be delivered. Shown exactly once: what the server
 * keeps is an argon2 hash, so there is no request that can fetch it again.
 */
export async function createTemporaryPassword(userId: string): Promise<TemporaryPassword> {
  return unwrap(
    await api.POST('/v1/admin/users/{user_id}/temporary-password', {
      params: { path: { user_id: userId } },
    }),
    'Could not issue a temporary password.',
  ) as TemporaryPassword;
}

// --- groups ----------------------------------------------------------------
export async function listGroups(
  search: string,
  page: { limit: number; offset: number },
): Promise<{ groups: AdminGroup[]; total: number }> {
  const data = unwrap(
    await api.GET('/v1/admin/groups', {
      params: { query: { search: search.trim() || undefined, ...page } },
    }),
    'Could not load groups.',
  );
  return { groups: data.groups as AdminGroup[], total: data.total };
}

export async function getGroup(groupId: string): Promise<AdminGroup> {
  return unwrap(
    await api.GET('/v1/admin/groups/{conversation_id}', {
      params: { path: { conversation_id: groupId } },
    }),
    'Could not load that group.',
  ) as AdminGroup;
}

export async function createGroup(input: {
  title: string;
  description?: string | null;
  member_ids: string[];
}): Promise<AdminGroup> {
  return unwrap(
    await api.POST('/v1/admin/groups', { body: input as never }),
    'Could not create the group.',
  ) as AdminGroup;
}

export async function updateGroup(
  groupId: string,
  changes: { title?: string; description?: string | null },
): Promise<AdminGroup> {
  return unwrap(
    await api.PATCH('/v1/admin/groups/{conversation_id}', {
      params: { path: { conversation_id: groupId } },
      body: changes as never,
    }),
    'Could not save the group.',
  ) as AdminGroup;
}

export async function addMembers(groupId: string, userIds: string[]): Promise<AdminGroup> {
  return unwrap(
    await api.POST('/v1/admin/groups/{conversation_id}/members', {
      params: { path: { conversation_id: groupId } },
      body: { user_ids: userIds },
    }),
    'Could not add those people.',
  ) as AdminGroup;
}

export async function removeMember(groupId: string, userId: string): Promise<AdminGroup> {
  return unwrap(
    await api.DELETE('/v1/admin/groups/{conversation_id}/members/{user_id}', {
      params: { path: { conversation_id: groupId, user_id: userId } },
    }),
    'Could not remove that person.',
  ) as AdminGroup;
}

export async function archiveGroup(groupId: string): Promise<void> {
  const result = await api.DELETE('/v1/admin/groups/{conversation_id}', {
    params: { path: { conversation_id: groupId } },
  });
  if (result.error) throw new Error(errorMessage(result.error, 'Could not archive the group.'));
}

// --- the opening numbers ---------------------------------------------------
export async function getStats(): Promise<AdminStats> {
  return unwrap(await api.GET('/v1/admin/stats', {}), 'Could not load statistics.') as AdminStats;
}

export async function getAssignableRoles(): Promise<string[]> {
  const data = unwrap(await api.GET('/v1/admin/roles', {}), 'Could not load roles.');
  return (data as { assignable: string[] }).assignable;
}
