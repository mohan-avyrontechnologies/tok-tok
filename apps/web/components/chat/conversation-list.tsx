'use client';

import { useState, type FormEvent } from 'react';

import { api, errorMessage } from '@/lib/api';
import type { ConversationSummary } from '@/lib/chat';
import { formatTime } from '@/lib/chat';
import { useT } from '@/lib/i18n';
import { useSocket } from '@/lib/socket';
import { Button } from '@/components/ui/button';

export function ConversationList({
  conversations,
  selectedId,
  presence,
  onSelect,
  onOpened,
  onNewGroup,
  onVoiceRoute,
  onReminders,
  loading,
}: {
  conversations: ConversationSummary[];
  selectedId: string | null;
  presence: Record<string, string>;
  onSelect: (id: string) => void;
  onOpened: (conversation: ConversationSummary) => void;
  onNewGroup: () => void;
  onVoiceRoute: () => void;
  onReminders: () => void;
  loading: boolean;
}) {
  const { state } = useSocket();
  const t = useT();
  const [email, setEmail] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function startConversation(event: FormEvent) {
    event.preventDefault();
    const address = email.trim().toLowerCase();
    if (!address) return;

    setBusy(true);
    setError(null);

    // Adding the contact resolves the email to a person; opening the
    // conversation is then by id. Two steps because the API deliberately has
    // no "find a user by fuzzy search" — that would let anyone enumerate
    // accounts.
    const contact = await api.POST('/v1/contacts', { body: { email: address } });
    if (contact.error || !contact.data) {
      setBusy(false);
      setError(errorMessage(contact.error, 'Could not find that person.'));
      return;
    }

    const opened = await api.POST('/v1/conversations/direct', {
      body: { user_id: contact.data.user_id },
    });
    setBusy(false);

    if (opened.error || !opened.data) {
      setError(errorMessage(opened.error, 'Could not open that conversation.'));
      return;
    }

    setEmail('');
    onOpened(opened.data as ConversationSummary);
  }

  return (
    <aside className="flex w-full shrink-0 flex-col border-r border-rule bg-surface md:w-[21rem]">
      <header className="flex flex-col gap-3 border-b border-rule px-4 py-4">
        <div className="flex items-center justify-between">
          <h1 className="text-lg font-bold tracking-tight text-ink">{t('chat.title')}</h1>
          <div className="flex items-center gap-3">
            <ConnectionBadge state={state} />
            <button
              type="button"
              onClick={onVoiceRoute}
              title={t('chat.sendByVoice')}
              aria-label={t('chat.sendByVoice')}
              className="flex size-7 items-center justify-center rounded-lg bg-accent text-white transition-transform hover:brightness-110 active:scale-95"
            >
              <svg viewBox="0 0 24 24" className="size-4" fill="none" stroke="currentColor" strokeWidth="2">
                <rect x="9" y="3" width="6" height="11" rx="3" />
                <path d="M6 11a6 6 0 0 0 12 0M12 17v4" strokeLinecap="round" />
              </svg>
            </button>
            <button
              type="button"
              onClick={onReminders}
              title={t('reminders.open')}
              aria-label={t('reminders.open')}
              className="flex size-7 items-center justify-center rounded-lg border border-rule text-ink-mid transition-colors hover:border-accent hover:text-ink"
            >
              {/* A clock face. The one glyph nobody has to be taught. */}
              <svg viewBox="0 0 24 24" className="size-4" fill="none" stroke="currentColor" strokeWidth="2">
                <circle cx="12" cy="12" r="9" />
                <path d="M12 7v5l3 2" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>
            <button
              type="button"
              onClick={onNewGroup}
              title={t('chat.newGroup')}
              aria-label={t('chat.newGroup')}
              className="flex size-7 items-center justify-center rounded-lg border border-rule text-ink-mid transition-colors hover:border-accent hover:text-ink"
            >
              <svg viewBox="0 0 24 24" className="size-4" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M12 6v12M6 12h12" strokeLinecap="round" />
              </svg>
            </button>
          </div>
        </div>
        <form onSubmit={startConversation} className="flex gap-2">
          <input
            type="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder={t('chat.startByEmail')}
            aria-label="Start a conversation by email address"
            className="h-9 min-w-0 flex-1 rounded-lg border border-rule bg-ground px-3 text-[13.5px] text-ink placeholder:text-ink-soft/70 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
          />
          <Button type="submit" loading={busy} className="h-9 shrink-0 px-3 text-[13px]">
            {t('chat.start')}
          </Button>
        </form>
        {error && (
          <p role="alert" className="text-[12.5px] text-danger">
            {error}
          </p>
        )}
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {loading && <ListSkeleton />}
        {!loading && conversations.length === 0 && <EmptyList />}

        <ul className="flex flex-col">
          {conversations.map((conversation) => {
            const active = conversation.id === selectedId;
            // A direct conversation is titled after the other person, so
            // that is who the presence dot belongs to. Groups have no single
            // "other".
            const other =
              conversation.type === 'direct'
                ? conversation.members.find((m) => m.display_name === conversation.title)
                : undefined;
            const online = other ? presence[other.user_id] === 'online' : false;

            return (
              <li key={conversation.id}>
                <button
                  type="button"
                  onClick={() => onSelect(conversation.id)}
                  aria-current={active ? 'true' : undefined}
                  className={[
                    'flex w-full items-center gap-3 px-4 py-3 text-left transition-colors duration-150',
                    active ? 'bg-accent-wash' : 'hover:bg-surface-raised',
                  ].join(' ')}
                >
                  <span className="relative shrink-0">
                    <Avatar name={conversation.title ?? '?'} url={conversation.avatar_url} />
                    {online && (
                      <span
                        aria-label="Online"
                        className="absolute -bottom-0.5 -right-0.5 size-3 rounded-full border-2 border-surface bg-presence"
                      />
                    )}
                  </span>

                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="flex items-baseline justify-between gap-2">
                      <span className="truncate text-[14.5px] font-semibold text-ink">
                        {conversation.title}
                      </span>
                      {conversation.last_message_at && (
                        <span className="shrink-0 text-[11px] text-ink-soft">
                          {formatTime(conversation.last_message_at)}
                        </span>
                      )}
                    </span>
                    <span className="flex items-center justify-between gap-2">
                      <span className="truncate text-[13px] text-ink-soft">
                        {conversation.last_message?.deleted_at
                          ? 'Message deleted'
                          : conversation.last_message?.type === 'system'
                            ? 'Group updated'
                            : (conversation.last_message?.body ??
                              (conversation.type === 'group'
                                ? t('chat.memberCount', { count: conversation.members.length })
                                : 'No messages yet'))}
                      </span>
                      {conversation.unread_count > 0 && (
                        <span className="shrink-0 rounded-full bg-accent px-1.5 py-0.5 text-[11px] font-semibold tabular-nums text-white">
                          {conversation.unread_count}
                        </span>
                      )}
                    </span>
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      </div>
    </aside>
  );
}

function ConnectionBadge({ state }: { state: string }) {
  const t = useT();
  const label =
    state === 'connected'
      ? t('chat.live')
      : state === 'connecting'
        ? t('chat.reconnecting')
        : t('chat.offline');
  const tone =
    state === 'connected'
      ? 'text-success'
      : state === 'connecting'
        ? 'text-accent-ink'
        : 'text-danger';
  return (
    <span
      aria-live="polite"
      className={`flex items-center gap-1.5 font-mono text-[10.5px] uppercase tracking-[0.1em] ${tone}`}
    >
      <span
        aria-hidden
        className={`size-1.5 rounded-full bg-current ${state === 'connecting' ? 'animate-pulse' : ''}`}
      />
      {label}
    </span>
  );
}

function Avatar({ name, url }: { name: string; url?: string | null }) {
  if (url) {
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={url} alt="" className="size-10 rounded-full object-cover" />;
  }
  return (
    <span
      aria-hidden
      className="flex size-10 items-center justify-center rounded-full bg-accent-wash text-sm font-semibold text-accent-ink"
    >
      {name.trim().charAt(0).toUpperCase() || '?'}
    </span>
  );
}

function EmptyList() {
  const t = useT();
  return (
    <div className="flex flex-col gap-2 px-5 py-10 text-center">
      <p className="text-[15px] font-semibold text-ink">{t('chat.noConversations')}</p>
      <p className="text-[13.5px] text-ink-soft">{t('chat.noConversationsHint')}</p>
    </div>
  );
}

function ListSkeleton() {
  return (
    <div aria-busy="true" className="flex flex-col gap-2 p-4">
      {[0, 1, 2, 3].map((i) => (
        <div key={i} className="h-14 animate-pulse rounded-lg bg-surface-raised" />
      ))}
    </div>
  );
}
