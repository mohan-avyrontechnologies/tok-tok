'use client';

/**
 * Groups, from the administrator's side.
 *
 * These are ordinary Tok-Tok groups — the same conversations members see in
 * their chat list — so everything here is membership and description.
 * Nothing on this screen reads a message, and there is no endpoint behind it
 * that could.
 */

import { useCallback, useEffect, useState } from 'react';

import { Button } from '@/components/ui/button';
import {
  addMembers,
  archiveGroup,
  createGroup,
  getGroup,
  listGroups,
  listUsers,
  removeMember,
  updateGroup,
  type AdminGroup,
  type AdminUser,
} from '@/lib/admin';

const PAGE_SIZE = 25;

export function GroupsPanel() {
  const [search, setSearch] = useState('');
  const [groups, setGroups] = useState<AdminGroup[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<AdminGroup | null>(null);
  const [creating, setCreating] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const page = await listGroups(search, { limit: PAGE_SIZE, offset: 0 });
      setGroups(page.groups);
      setTotal(page.total);
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not load groups.');
    }
    setLoading(false);
  }, [search]);

  useEffect(() => {
    const timer = setTimeout(() => void load(), 250);
    return () => clearTimeout(timer);
  }, [load]);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-3 rounded-xl border border-rule bg-surface p-4 sm:flex-row sm:items-end">
        <label className="flex flex-1 flex-col gap-1.5 text-[13px] font-medium text-ink">
          Search groups
          <input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Engineering, HR, Marketing…"
            className="rounded-lg border border-rule bg-ground px-3 py-2 text-[14px] font-normal text-ink transition-colors placeholder:text-ink-soft/70 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
          />
        </label>
        <Button onClick={() => setCreating(true)}>New group</Button>
      </div>

      {error && (
        <p role="alert" className="text-[13.5px] text-danger">
          {error}
        </p>
      )}

      <p className="text-[12.5px] text-ink-soft">
        {loading ? 'Loading…' : `${total} ${total === 1 ? 'group' : 'groups'}`}
      </p>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {groups.map((group) => (
          <button
            key={group.id}
            type="button"
            onClick={() => void getGroup(group.id).then(setOpen).catch(() => setOpen(group))}
            className="flex flex-col items-start gap-1.5 rounded-xl border border-rule bg-surface p-4 text-left transition-colors hover:border-accent"
          >
            <span className="text-[15px] font-semibold text-ink">{group.title}</span>
            {group.description && (
              <span className="line-clamp-2 text-[12.5px] text-ink-soft">{group.description}</span>
            )}
            <span className="mt-1 font-mono text-[11.5px] uppercase tracking-[0.1em] text-ink-soft">
              {group.member_count} {group.member_count === 1 ? 'member' : 'members'}
            </span>
          </button>
        ))}
        {groups.length === 0 && !loading && (
          <p className="text-[13.5px] text-ink-soft">No groups yet.</p>
        )}
      </div>

      {creating && (
        <GroupDialog
          onClose={() => setCreating(false)}
          onDone={() => {
            setCreating(false);
            void load();
          }}
        />
      )}

      {open && (
        <GroupDialog
          group={open}
          onClose={() => setOpen(null)}
          onDone={() => {
            setOpen(null);
            void load();
          }}
        />
      )}
    </div>
  );
}

/**
 * Create or edit, in one dialog.
 *
 * The two are nearly the same form, and splitting them would mean keeping
 * two member pickers in step. Creating differs only in that members are
 * gathered before the group exists rather than added to it afterwards.
 */
function GroupDialog({
  group,
  onClose,
  onDone,
}: {
  group?: AdminGroup;
  onClose: () => void;
  onDone: () => void;
}) {
  const editing = Boolean(group);
  const [title, setTitle] = useState(group?.title ?? '');
  const [description, setDescription] = useState(group?.description ?? '');
  const [members, setMembers] = useState(group?.members ?? []);
  const [picked, setPicked] = useState<AdminUser[]>([]);
  const [query, setQuery] = useState('');
  const [found, setFound] = useState<AdminUser[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  useEffect(() => {
    if (!query.trim()) {
      setFound([]);
      return;
    }
    const timer = setTimeout(() => {
      void listUsers({ search: query }, { limit: 8, offset: 0 })
        .then((page) => setFound(page.users))
        .catch(() => setFound([]));
    }, 250);
    return () => clearTimeout(timer);
  }, [query]);

  const alreadyIn = new Set([...members.map((m) => m.user_id), ...picked.map((p) => p.id)]);

  async function save() {
    setBusy(true);
    setError(null);
    try {
      if (!editing) {
        await createGroup({
          title: title.trim(),
          description: description.trim() || null,
          member_ids: picked.map((p) => p.id),
        });
      } else if (group) {
        await updateGroup(group.id, {
          title: title.trim(),
          description: description.trim() || null,
        });
        if (picked.length) await addMembers(group.id, picked.map((p) => p.id));
      }
      onDone();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not save the group.');
      setBusy(false);
    }
  }

  async function drop(userId: string) {
    if (!group) return;
    try {
      const updated = await removeMember(group.id, userId);
      setMembers(updated.members);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not remove that person.');
    }
  }

  async function archive() {
    if (!group) return;
    setBusy(true);
    try {
      await archiveGroup(group.id);
      onDone();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not archive the group.');
      setBusy(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-ink/40 p-0 sm:items-center sm:p-4"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={editing ? `Edit ${group?.title}` : 'New group'}
        className="tt-rise flex max-h-[90vh] w-full max-w-[32rem] flex-col gap-4 overflow-y-auto rounded-t-xl border border-rule bg-surface p-6 sm:rounded-xl"
      >
        <div className="flex items-center justify-between">
          <h2 className="text-[18px] font-bold tracking-tight text-ink">
            {editing ? 'Group' : 'New group'}
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="text-[13px] text-ink-soft transition-colors hover:text-ink"
          >
            Close
          </button>
        </div>

        <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
          Name
          <input
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            placeholder="Engineering"
            className="rounded-lg border border-rule bg-ground px-3 py-2 text-[14px] font-normal text-ink transition-colors focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
          />
        </label>

        <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
          Description
          <textarea
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            rows={2}
            placeholder="What this group is for"
            className="resize-none rounded-lg border border-rule bg-ground px-3 py-2 text-[14px] font-normal text-ink transition-colors focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
          />
        </label>

        {editing && members.length > 0 && (
          <section className="flex flex-col gap-2">
            <h3 className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-soft">
              Members ({members.length})
            </h3>
            <ul className="flex flex-col gap-1.5">
              {members.map((member) => (
                <li
                  key={member.user_id}
                  className="flex items-center justify-between gap-3 rounded-lg border border-rule px-3 py-1.5"
                >
                  <span className="flex min-w-0 flex-col">
                    <span className="truncate text-[13.5px] text-ink">{member.display_name}</span>
                    <span className="text-[11.5px] text-ink-soft">
                      {member.role}
                      {member.department ? ` · ${member.department}` : ''}
                    </span>
                  </span>
                  <button
                    type="button"
                    onClick={() => void drop(member.user_id)}
                    className="shrink-0 text-[12px] text-ink-soft transition-colors hover:text-danger"
                  >
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}

        <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
          Add people
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search by name, email or department"
            className="rounded-lg border border-rule bg-ground px-3 py-2 text-[14px] font-normal text-ink transition-colors placeholder:text-ink-soft/70 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
          />
        </label>

        {found.length > 0 && (
          <ul className="flex flex-col gap-1">
            {found
              .filter((candidate) => !alreadyIn.has(candidate.id))
              .map((candidate) => (
                <li key={candidate.id}>
                  <button
                    type="button"
                    onClick={() => {
                      setPicked((current) => [...current, candidate]);
                      setQuery('');
                    }}
                    className="flex w-full items-center justify-between gap-3 rounded-lg border border-rule px-3 py-1.5 text-left transition-colors hover:border-accent"
                  >
                    <span className="truncate text-[13.5px] text-ink">
                      {candidate.display_name}
                    </span>
                    <span className="shrink-0 text-[11.5px] text-ink-soft">
                      {candidate.department ?? candidate.email}
                    </span>
                  </button>
                </li>
              ))}
          </ul>
        )}

        {picked.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {picked.map((person) => (
              <button
                key={person.id}
                type="button"
                onClick={() => setPicked((c) => c.filter((p) => p.id !== person.id))}
                className="rounded-full bg-accent-wash px-2.5 py-1 text-[12.5px] text-accent-ink"
              >
                {person.display_name} ×
              </button>
            ))}
          </div>
        )}

        {error && (
          <p role="alert" className="text-[13px] text-danger">
            {error}
          </p>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <Button onClick={() => void save()} loading={busy} disabled={!title.trim()}>
            {editing ? 'Save group' : 'Create group'}
          </Button>
          {editing && (
            <button
              type="button"
              onClick={() => void archive()}
              className="rounded-full border border-danger px-4 py-1.5 text-[13px] text-danger transition-colors hover:bg-danger-wash"
            >
              Archive group
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
