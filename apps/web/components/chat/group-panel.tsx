'use client';

import { useState } from 'react';

import { Button } from '@/components/ui/button';
import { api, errorMessage } from '@/lib/api';
import type { ConversationSummary } from '@/lib/chat';

const ROLE_LABEL: Record<string, string> = {
  owner: 'Owner',
  admin: 'Admin',
  member: '',
};

export function GroupPanel({
  conversation,
  viewerId,
  onChanged,
  onLeft,
  onClose,
}: {
  conversation: ConversationSummary;
  viewerId: string;
  onChanged: () => void;
  onLeft: () => void;
  onClose: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [inviteCode, setInviteCode] = useState<string | null>(null);
  const [addEmail, setAddEmail] = useState('');
  const [title, setTitle] = useState(conversation.title ?? '');

  const myRole = conversation.members.find((m) => m.user_id === viewerId)?.role ?? 'member';
  const isOwner = myRole === 'owner';
  const canManage = isOwner || myRole === 'admin';
  const rank = { owner: 2, admin: 1, member: 0 } as const;

  async function run(action: () => Promise<{ error?: unknown }>, fallback: string) {
    setBusy(true);
    setError(null);
    const result = await action();
    setBusy(false);
    if (result.error) {
      setError(errorMessage(result.error, fallback));
      return false;
    }
    onChanged();
    return true;
  }

  async function rename() {
    const next = title.trim();
    if (!next || next === conversation.title) return;
    await run(
      () => api.PATCH('/v1/groups/{conversation_id}', {
        params: { path: { conversation_id: conversation.id } },
        body: { title: next },
      }),
      'Could not rename the group.',
    );
  }

  async function addByEmail() {
    const email = addEmail.trim().toLowerCase();
    if (!email) return;
    setBusy(true);
    setError(null);

    // Resolve the address to a person first: the API has no fuzzy people
    // search, so adding by email goes through contacts.
    const contact = await api.POST('/v1/contacts', { body: { email } });
    if (contact.error || !contact.data) {
      setBusy(false);
      setError(errorMessage(contact.error, 'Could not find that person.'));
      return;
    }
    setBusy(false);
    const ok = await run(
      () => api.POST('/v1/groups/{conversation_id}/members', {
        params: { path: { conversation_id: conversation.id } },
        body: { member_ids: [contact.data.user_id] },
      }),
      'Could not add them.',
    );
    if (ok) setAddEmail('');
  }

  async function setRole(memberId: string, role: 'admin' | 'member') {
    await run(
      () => api.PATCH('/v1/groups/{conversation_id}/members/{member_id}', {
        params: { path: { conversation_id: conversation.id, member_id: memberId } },
        body: { role },
      }),
      'Could not change that role.',
    );
  }

  async function removeMember(memberId: string) {
    const leaving = memberId === viewerId;
    const ok = await run(
      () => api.DELETE('/v1/groups/{conversation_id}/members/{member_id}', {
        params: { path: { conversation_id: conversation.id, member_id: memberId } },
      }),
      leaving ? 'Could not leave the group.' : 'Could not remove them.',
    );
    if (ok && leaving) onLeft();
  }

  async function createInvite() {
    setBusy(true);
    setError(null);
    const result = await api.POST('/v1/groups/{conversation_id}/invites', {
      params: { path: { conversation_id: conversation.id } },
      body: { expires_in_hours: 168 },
    });
    setBusy(false);
    if (result.error || !result.data) {
      setError(errorMessage(result.error, 'Could not create an invite link.'));
      return;
    }
    setInviteCode(result.data.code);
  }

  return (
    <aside className="flex w-full shrink-0 flex-col gap-5 overflow-y-auto border-l border-rule bg-surface p-5 md:w-[20rem]">
      <div className="flex items-start justify-between gap-3">
        <h2 className="text-[15px] font-bold tracking-tight text-ink">Group</h2>
        <button
          type="button"
          onClick={onClose}
          className="text-[13px] text-ink-soft hover:text-ink"
        >
          Close
        </button>
      </div>

      {error && (
        <p role="alert" className="rounded-lg border border-danger bg-danger-wash px-3 py-2 text-[13px] text-danger">
          {error}
        </p>
      )}

      <section className="flex flex-col gap-2">
        <label htmlFor="group-title" className="text-[12.5px] font-medium text-ink">
          Name
        </label>
        <div className="flex gap-2">
          <input
            id="group-title"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            disabled={!canManage}
            className="h-9 min-w-0 flex-1 rounded-lg border border-rule bg-ground px-3 text-[13.5px] text-ink disabled:opacity-60 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
          />
          {canManage && (
            <Button
              variant="secondary"
              onClick={() => void rename()}
              disabled={busy || title.trim() === conversation.title}
              className="h-9 shrink-0 px-3 text-[13px]"
            >
              Save
            </Button>
          )}
        </div>
      </section>

      <section className="flex flex-col gap-2">
        <h3 className="text-[12.5px] font-medium text-ink">
          {conversation.members.length} members
        </h3>
        <ul className="flex flex-col gap-1">
          {[...conversation.members]
            .sort((a, b) => rank[b.role] - rank[a.role] || a.display_name.localeCompare(b.display_name))
            .map((member) => {
              const isMe = member.user_id === viewerId;
              // Mirrors the server rule: you can always leave, otherwise you
              // must strictly outrank them.
              const canRemove = isMe || (canManage && rank[myRole] > rank[member.role]);
              return (
                <li
                  key={member.user_id}
                  className="flex items-center justify-between gap-2 rounded-lg px-2 py-1.5 hover:bg-surface-raised"
                >
                  <span className="flex min-w-0 items-center gap-2">
                    <span
                      aria-hidden
                      className="flex size-7 shrink-0 items-center justify-center rounded-full bg-accent-wash text-[11px] font-semibold text-accent-ink"
                    >
                      {member.display_name.charAt(0).toUpperCase()}
                    </span>
                    <span className="truncate text-[13.5px] text-ink">
                      {member.display_name}
                      {isMe && <span className="text-ink-soft"> (you)</span>}
                    </span>
                    {ROLE_LABEL[member.role] && (
                      <span className="shrink-0 rounded border border-rule bg-surface-raised px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-[0.06em] text-ink-soft">
                        {ROLE_LABEL[member.role]}
                      </span>
                    )}
                  </span>

                  <span className="flex shrink-0 gap-1.5">
                    {isOwner && !isMe && member.role !== 'owner' && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          void setRole(member.user_id, member.role === 'admin' ? 'member' : 'admin')
                        }
                        className="text-[12px] text-accent-ink underline-offset-2 hover:underline disabled:opacity-50"
                      >
                        {member.role === 'admin' ? 'Demote' : 'Promote'}
                      </button>
                    )}
                    {canRemove && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void removeMember(member.user_id)}
                        className="text-[12px] text-danger underline-offset-2 hover:underline disabled:opacity-50"
                      >
                        {isMe ? 'Leave' : 'Remove'}
                      </button>
                    )}
                  </span>
                </li>
              );
            })}
        </ul>
      </section>

      {canManage && (
        <section className="flex flex-col gap-2 border-t border-rule-soft pt-4">
          <label htmlFor="group-add" className="text-[12.5px] font-medium text-ink">
            Add someone
          </label>
          <div className="flex gap-2">
            <input
              id="group-add"
              type="email"
              value={addEmail}
              onChange={(event) => setAddEmail(event.target.value)}
              placeholder="their@email.com"
              className="h-9 min-w-0 flex-1 rounded-lg border border-rule bg-ground px-3 text-[13.5px] text-ink placeholder:text-ink-soft/70 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
            />
            <Button
              onClick={() => void addByEmail()}
              loading={busy}
              className="h-9 shrink-0 px-3 text-[13px]"
            >
              Add
            </Button>
          </div>

          <Button
            variant="secondary"
            onClick={() => void createInvite()}
            disabled={busy}
            className="mt-2 h-9 text-[13px]"
          >
            Create invite link
          </Button>
          {inviteCode && (
            <div className="flex flex-col gap-1">
              <p className="text-[12px] text-ink-soft">Expires in 7 days. Share this code:</p>
              <code className="select-all break-all rounded-lg border border-rule bg-ground px-2.5 py-2 font-mono text-[11.5px] text-ink">
                {inviteCode}
              </code>
            </div>
          )}
        </section>
      )}
    </aside>
  );
}
