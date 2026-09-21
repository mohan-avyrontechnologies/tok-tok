'use client';

import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';

import { ConversationList } from '@/components/chat/conversation-list';
import { GroupPanel } from '@/components/chat/group-panel';
import { NewGroupDialog } from '@/components/chat/new-group-dialog';
import { RoutingPanel } from '@/components/chat/routing-panel';
import { ReminderBanner } from '@/components/reminders/reminder-banner';
import { ReminderPanel } from '@/components/reminders/reminder-panel';
import { Thread } from '@/components/chat/thread';
import { api } from '@/lib/api';
import { isAdmin, useAuth, useRequireAuth } from '@/lib/auth';
import type { ConversationSummary } from '@/lib/chat';
import { useT } from '@/lib/i18n';
import { useSocket, useSocketEvent } from '@/lib/socket';

export default function ChatPage() {
  const { status } = useRequireAuth();
  const { user } = useAuth();
  const t = useT();
  const { epoch, emit } = useSocket();

  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [presence, setPresence] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [showGroupPanel, setShowGroupPanel] = useState(false);
  const [showNewGroup, setShowNewGroup] = useState(false);
  const [showRouting, setShowRouting] = useState(false);
  const [showReminders, setShowReminders] = useState(false);

  const refresh = useCallback(async () => {
    const { data } = await api.GET('/v1/conversations');
    if (data) setConversations(data.conversations as ConversationSummary[]);
    setLoading(false);
  }, []);

  // Re-runs on every reconnect, so the list reflects anything that happened
  // while this tab was offline.
  useEffect(() => {
    if (status !== 'authenticated') return;
    void refresh();
  }, [status, epoch, refresh]);

  // A message in a conversation that is not open still has to move that row
  // to the top and bump its unread badge.
  useSocketEvent('message:new', () => void refresh());
  useSocketEvent('receipt:update', () => void refresh());

  useSocketEvent('presence:update', (payload) => {
    setPresence((current) => ({ ...current, [payload.user_id]: payload.status }));
  });

  // Someone started a conversation with us while we were already online. Our
  // socket joined its rooms at connect time, so this one needs joining now or
  // the first message would not arrive until a reload.
  useSocketEvent('conversation:created', (payload) => {
    void (async () => {
      await emit('conversation:join', { conversation_id: payload.conversation_id });
      await refresh();
    })();
  });

  const selected = conversations.find((c) => c.id === selectedId) ?? null;

  const openConversation = useCallback(
    async (conversation: ConversationSummary) => {
      setConversations((current) =>
        current.some((c) => c.id === conversation.id) ? current : [conversation, ...current],
      );
      setSelectedId(conversation.id);
      // Join the room explicitly: this conversation did not exist when the
      // socket connected, so the server has not put us in it yet.
      await emit('conversation:join', { conversation_id: conversation.id });
      await refresh();
    },
    [emit, refresh],
  );

  if (status === 'loading') {
    return (
      <div className="flex min-h-dvh items-center justify-center" aria-busy="true">
        <div
          aria-hidden
          className="size-6 animate-spin rounded-full border-2 border-rule border-t-accent"
        />
      </div>
    );
  }

  return (
    <div className="flex h-dvh flex-col">
      <div className="flex min-h-0 flex-1">
        {/* On narrow screens the list and the thread are separate views:
            showing a 21rem sidebar next to a thread on a phone gives neither
            of them room. */}
        <div className={selected ? 'hidden md:flex' : 'flex flex-1 md:flex-none'}>
          <ConversationList
            conversations={conversations}
            selectedId={selectedId}
            presence={presence}
            loading={loading}
            onSelect={(id) => {
              setSelectedId(id);
              setShowGroupPanel(false);
            }}
            onOpened={(c) => void openConversation(c)}
            onNewGroup={() => setShowNewGroup(true)}
            onVoiceRoute={() => setShowRouting(true)}
            onReminders={() => setShowReminders(true)}
          />
        </div>

        {selected ? (
          <div className="flex min-h-0 flex-1 flex-col">
            <button
              type="button"
              onClick={() => setSelectedId(null)}
              className="border-b border-rule bg-surface px-4 py-2 text-left text-[13px] font-medium text-accent-ink md:hidden"
            >
              ← All chats
            </button>
            <Thread
              conversation={selected}
              onActivity={() => void refresh()}
              onOpenGroup={() => setShowGroupPanel((open) => !open)}
            />
          </div>
        ) : (
          <div className="hidden flex-1 flex-col items-center justify-center gap-3 bg-ground px-6 text-center md:flex">
            <p className="text-[18px] font-semibold text-ink">{t('chat.pickOne')}</p>
            <p className="max-w-[36ch] text-[14.5px] text-ink-soft">
              {t('chat.pickOneHint')}
            </p>
          </div>
        )}
        {selected?.type === 'group' && showGroupPanel && user && (
          <GroupPanel
            conversation={selected}
            viewerId={user.id}
            onChanged={() => void refresh()}
            onLeft={() => {
              setSelectedId(null);
              setShowGroupPanel(false);
              void refresh();
            }}
            onClose={() => setShowGroupPanel(false)}
          />
        )}
      </div>

      {showRouting && (
        <RoutingPanel
          onClose={() => setShowRouting(false)}
          onDelivered={() => void refresh()}
        />
      )}

      {showReminders && <ReminderPanel onClose={() => setShowReminders(false)} />}

      {/* Fires on `reminder:due` from the worker sweep. Rendered at the page
          level rather than inside the panel: a reminder coming due has to
          reach the user whether or not they happen to have the panel open. */}
      <ReminderBanner onOpen={() => setShowReminders(true)} />

      {showNewGroup && (
        <NewGroupDialog
          onClose={() => setShowNewGroup(false)}
          onCreated={(conversation) => {
            setShowNewGroup(false);
            void openConversation(conversation);
          }}
        />
      )}

      <footer className="flex items-center justify-between border-t border-rule bg-surface px-4 py-2">
        <span className="truncate text-[13px] text-ink-soft">
          {t('chat.signedInAs', { name: user?.display_name ?? '' })}
        </span>
        {isAdmin(user) && (
          <Link
            href="/admin"
            className="text-[13px] font-medium text-accent-ink underline-offset-4 hover:underline"
          >
            Admin
          </Link>
        )}
        <Link
          href="/profile"
          className="text-[13px] font-medium text-accent-ink underline-offset-4 hover:underline"
        >
          {t('chat.profile')}
        </Link>
      </footer>
    </div>
  );
}
