'use client';

import { useEffect, useRef, useState, type FormEvent } from 'react';

import { Button } from '@/components/ui/button';
import { api, errorMessage } from '@/lib/api';
import type { ConversationSummary } from '@/lib/chat';

type Mode = 'create' | 'join';

export function NewGroupDialog({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated: (conversation: ConversationSummary) => void;
}) {
  const [mode, setMode] = useState<Mode>('create');
  const [title, setTitle] = useState('');
  const [emails, setEmails] = useState('');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const firstField = useRef<HTMLInputElement>(null);

  // Focus lands inside the dialog, and Escape closes it — a modal that traps
  // neither is a modal that keyboard users cannot escape.
  useEffect(() => {
    firstField.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  async function createGroup(event: FormEvent) {
    event.preventDefault();
    const name = title.trim();
    if (!name) return;

    setBusy(true);
    setError(null);

    // Each address is resolved to a person through contacts; the API has no
    // fuzzy people search by design.
    const addresses = emails
      .split(',')
      .map((value) => value.trim().toLowerCase())
      .filter(Boolean);

    const memberIds: string[] = [];
    for (const email of addresses) {
      const contact = await api.POST('/v1/contacts', { body: { email } });
      if (contact.error || !contact.data) {
        setBusy(false);
        setError(`No Tok-Tok account uses ${email}.`);
        return;
      }
      memberIds.push(contact.data.user_id);
    }

    const created = await api.POST('/v1/groups', { body: { title: name, member_ids: memberIds } });
    setBusy(false);

    if (created.error || !created.data) {
      setError(errorMessage(created.error, 'Could not create the group.'));
      return;
    }
    onCreated(created.data as ConversationSummary);
  }

  async function joinGroup(event: FormEvent) {
    event.preventDefault();
    const value = code.trim();
    if (!value) return;

    setBusy(true);
    setError(null);
    const joined = await api.POST('/v1/groups/join', { body: { code: value } });
    setBusy(false);

    if (joined.error || !joined.data) {
      setError(errorMessage(joined.error, 'That invite link is not valid any more.'));
      return;
    }
    onCreated(joined.data as ConversationSummary);
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="new-group-title"
        className="tt-rise flex w-full max-w-[26rem] flex-col gap-5 rounded-xl border border-rule bg-surface p-6 shadow-lg"
      >
        <h2 id="new-group-title" className="text-[19px] font-bold tracking-tight text-ink">
          {mode === 'create' ? 'New group' : 'Join a group'}
        </h2>

        <div className="flex gap-1 rounded-lg bg-surface-raised p-1">
          {(['create', 'join'] as const).map((value) => (
            <button
              key={value}
              type="button"
              onClick={() => {
                setMode(value);
                setError(null);
              }}
              aria-pressed={mode === value}
              className={[
                'flex-1 rounded-md px-3 py-1.5 text-[13px] font-medium transition-colors',
                mode === value ? 'bg-surface text-ink shadow-sm' : 'text-ink-soft hover:text-ink',
              ].join(' ')}
            >
              {value === 'create' ? 'Create' : 'Join by code'}
            </button>
          ))}
        </div>

        {mode === 'create' ? (
          <form onSubmit={createGroup} className="flex flex-col gap-3">
            <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
              Group name
              <input
                ref={firstField}
                value={title}
                onChange={(event) => setTitle(event.target.value)}
                placeholder="Developers"
                className="h-10 rounded-lg border border-rule bg-ground px-3 text-[14px] font-normal text-ink placeholder:text-ink-soft/70 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
              />
            </label>
            <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
              People
              <input
                value={emails}
                onChange={(event) => setEmails(event.target.value)}
                placeholder="uday@example.com, priya@example.com"
                className="h-10 rounded-lg border border-rule bg-ground px-3 text-[14px] font-normal text-ink placeholder:text-ink-soft/70 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
              />
              <span className="text-[12px] font-normal text-ink-soft">
                Comma separated. You can add more later.
              </span>
            </label>
            {error && (
              <p role="alert" className="text-[13px] text-danger">
                {error}
              </p>
            )}
            <div className="mt-1 flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={onClose}>
                Cancel
              </Button>
              <Button type="submit" loading={busy} disabled={!title.trim()}>
                Create group
              </Button>
            </div>
          </form>
        ) : (
          <form onSubmit={joinGroup} className="flex flex-col gap-3">
            <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
              Invite code
              <input
                ref={firstField}
                value={code}
                onChange={(event) => setCode(event.target.value)}
                placeholder="Paste the code you were sent"
                className="h-10 rounded-lg border border-rule bg-ground px-3 font-mono text-[13px] font-normal text-ink placeholder:font-sans placeholder:text-ink-soft/70 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
              />
            </label>
            {error && (
              <p role="alert" className="text-[13px] text-danger">
                {error}
              </p>
            )}
            <div className="mt-1 flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={onClose}>
                Cancel
              </Button>
              <Button type="submit" loading={busy} disabled={!code.trim()}>
                Join
              </Button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
