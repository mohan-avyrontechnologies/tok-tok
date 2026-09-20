/**
 * Conversations.
 *
 * The list is live: `message:new` moves a row to the top and updates its
 * preview without a refetch, and the epoch bump on reconnect pulls whatever
 * was missed while the socket was down. Both matter more on a phone than in a
 * browser tab, because a phone spends most of its life with the socket closed.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  FlatList,
  Pressable,
  RefreshControl,
  Text,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useRouter } from 'expo-router';
import Animated, { FadeIn, LinearTransition } from 'react-native-reanimated';

import { Waveform } from '@/components/brand';
import { Avatar, ConnectionBanner, Divider, EmptyState, Screen, Skeleton } from '@/components/ui';
import { NewChatSheet } from '@/components/new-chat-sheet';
import { VoiceSheet } from '@/components/voice-sheet';
import { api } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import {
  conversationTitle,
  formatListTime,
  otherMember,
  type ConversationSummary,
} from '@/lib/chat';
import { useSocket, useSocketEvent } from '@/lib/socket';
import { useTheme, type as typeScale } from '@/lib/theme';

export default function Chats() {
  const theme = useTheme();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { user } = useAuth();
  const { state, epoch } = useSocket();

  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [online, setOnline] = useState<Record<string, boolean>>({});
  const [composing, setComposing] = useState(false);
  const [speaking, setSpeaking] = useState(false);

  const load = useCallback(async () => {
    try {
      const { data } = await api.GET('/v1/conversations');
      if (data) setConversations(data.conversations as ConversationSummary[]);
    } catch {
      // Leave whatever is on screen. A list that empties itself because one
      // refresh failed is worse than a slightly stale list.
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  // Re-runs on every reconnect, which is the resync path.
  useEffect(() => {
    void load();
  }, [load, epoch]);

  useSocketEvent('message:new', (payload) => {
    setConversations((current) => {
      const index = current.findIndex((c) => c.id === payload.conversation_id);
      if (index === -1) {
        // A conversation we do not know about yet — someone messaged first.
        void load();
        return current;
      }
      const existing = current[index]!;
      const mine = payload.sender_id === user?.id;
      const updated: ConversationSummary = {
        ...existing,
        last_seq: payload.seq,
        last_message_at: payload.created_at as unknown as string,
        last_message: {
          id: payload.id,
          seq: payload.seq,
          sender_id: payload.sender_id,
          type: payload.type,
          body: payload.body ?? null,
          created_at: payload.created_at as unknown as string,
          deleted_at: null,
        },
        // Your own message is read by definition — you just sent it.
        unread_count: mine ? existing.unread_count : existing.unread_count + 1,
      };
      return [updated, ...current.filter((_, i) => i !== index)];
    });
  });

  useSocketEvent('conversation:created', () => void load());

  useSocketEvent('presence:update', (payload) => {
    setOnline((current) => ({ ...current, [payload.user_id]: payload.status === 'online' }));
  });

  const visible = useMemo(() => conversations.filter((c) => !c.archived), [conversations]);

  return (
    <Screen>
      <View
        style={{
          paddingTop: insets.top + theme.space[3],
          paddingHorizontal: theme.space[5],
          paddingBottom: theme.space[3],
          flexDirection: 'row',
          alignItems: 'center',
          justifyContent: 'space-between',
          backgroundColor: theme.color.surface,
        }}
      >
        <Text style={[typeScale.title, { color: theme.color.ink, letterSpacing: -0.4 }]}>
          Chats
        </Text>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: theme.space[2] }}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Send a message by voice"
          onPress={() => setSpeaking(true)}
          hitSlop={10}
          style={({ pressed }) => ({
            width: 40,
            height: 40,
            borderRadius: 20,
            alignItems: 'center',
            justifyContent: 'center',
            backgroundColor: theme.color.accentWash,
            opacity: pressed ? 0.85 : 1,
          })}
        >
          <Waveform height={16} color={theme.color.accentInk} animated={false} />
        </Pressable>

        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Start a new chat"
          onPress={() => setComposing(true)}
          hitSlop={10}
          style={({ pressed }) => ({
            width: 40,
            height: 40,
            borderRadius: 20,
            alignItems: 'center',
            justifyContent: 'center',
            backgroundColor: theme.color.accent,
            opacity: pressed ? 0.85 : 1,
          })}
        >
          <Text style={{ color: '#FFFFFF', fontSize: 24, lineHeight: 28, marginTop: -2 }}>+</Text>
        </Pressable>
        </View>
      </View>

      <ConnectionBanner state={state} />

      {loading ? (
        <ConversationSkeletons />
      ) : visible.length === 0 ? (
        <EmptyState
          title="No conversations yet"
          detail="Tap + to start one with someone's email address."
        />
      ) : (
        <FlatList
          data={visible}
          keyExtractor={(item) => item.id}
          ItemSeparatorComponent={Divider}
          contentContainerStyle={{ paddingBottom: theme.space[6] }}
          refreshControl={
            <RefreshControl
              refreshing={refreshing}
              onRefresh={() => {
                setRefreshing(true);
                void load();
              }}
              tintColor={theme.color.accent}
              colors={[theme.color.accent]}
            />
          }
          renderItem={({ item, index }) => (
            <ConversationRow
              conversation={item}
              viewerId={user?.id ?? ''}
              online={online}
              index={index}
              onPress={() => router.push(`/(app)/thread/${item.id}`)}
            />
          )}
        />
      )}

      {speaking && (
        <VoiceSheet onClose={() => setSpeaking(false)} onDelivered={() => void load()} />
      )}

      {composing && (
        <NewChatSheet
          onClose={() => setComposing(false)}
          onOpened={(conversationId) => {
            setComposing(false);
            void load();
            router.push(`/(app)/thread/${conversationId}`);
          }}
        />
      )}
    </Screen>
  );
}

function ConversationRow({
  conversation,
  viewerId,
  online,
  index,
  onPress,
}: {
  conversation: ConversationSummary;
  viewerId: string;
  online: Record<string, boolean>;
  index: number;
  onPress: () => void;
}) {
  const theme = useTheme();
  const title = conversationTitle(conversation, viewerId);
  const other = otherMember(conversation, viewerId);
  const unread = conversation.unread_count > 0;

  const preview = conversation.last_message;
  const previewText = preview?.deleted_at
    ? 'Message deleted'
    : preview?.type === 'voice'
      ? 'Voice message'
      : preview?.type === 'image'
        ? 'Photo'
        : preview?.type === 'file'
          ? 'Document'
          : (preview?.body ?? 'No messages yet');

  return (
    <Animated.View
      // Staggered only for the first screenful; beyond that the delay would
      // outlast the scroll and rows would fade in after you reached them.
      entering={FadeIn.delay(Math.min(index, 8) * 28).duration(220)}
      layout={LinearTransition.springify().damping(30).stiffness(320)}
    >
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${title}. ${unread ? `${conversation.unread_count} unread.` : ''}`}
        onPress={onPress}
        android_ripple={{ color: theme.color.ruleSoft }}
        style={{
          flexDirection: 'row',
          alignItems: 'center',
          gap: theme.space[3],
          paddingHorizontal: theme.space[5],
          paddingVertical: theme.space[3],
          minHeight: 72,
          backgroundColor: theme.color.surface,
        }}
      >
        <Avatar name={title} online={other ? online[other.user_id] : undefined} />

        <View style={{ flex: 1, gap: 2 }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: theme.space[2] }}>
            <Text
              numberOfLines={1}
              style={[
                typeScale.bodyMedium,
                { color: theme.color.ink, flex: 1, fontWeight: unread ? '700' : '500' },
              ]}
            >
              {title}
            </Text>
            <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
              {formatListTime(conversation.last_message_at)}
            </Text>
          </View>

          <View style={{ flexDirection: 'row', alignItems: 'center', gap: theme.space[2] }}>
            <Text
              numberOfLines={1}
              style={[
                typeScale.label,
                {
                  color: unread ? theme.color.inkMid : theme.color.inkSoft,
                  flex: 1,
                  fontStyle: preview?.deleted_at ? 'italic' : 'normal',
                },
              ]}
            >
              {previewText}
            </Text>
            {unread && (
              <View
                style={{
                  minWidth: 22,
                  height: 22,
                  borderRadius: 11,
                  paddingHorizontal: 6,
                  alignItems: 'center',
                  justifyContent: 'center',
                  backgroundColor: theme.color.accent,
                }}
              >
                <Text style={{ color: '#FFFFFF', fontSize: 11, fontWeight: '700' }}>
                  {conversation.unread_count > 99 ? '99+' : conversation.unread_count}
                </Text>
              </View>
            )}
          </View>
        </View>
      </Pressable>
    </Animated.View>
  );
}

function ConversationSkeletons() {
  const theme = useTheme();
  return (
    <View>
      {Array.from({ length: 7 }, (_, index) => (
        <View
          key={index}
          style={{
            flexDirection: 'row',
            alignItems: 'center',
            gap: theme.space[3],
            paddingHorizontal: theme.space[5],
            paddingVertical: theme.space[3],
            minHeight: 72,
            backgroundColor: theme.color.surface,
          }}
        >
          <Skeleton width={44} height={44} radius={22} />
          <View style={{ flex: 1, gap: theme.space[2] }}>
            {/* Widths vary so the placeholder reads as names, not as a grid. */}
            <Skeleton width={`${45 + ((index * 13) % 30)}%` as `${number}%`} height={13} />
            <Skeleton width={`${60 + ((index * 7) % 25)}%` as `${number}%`} height={11} />
          </View>
        </View>
      ))}
    </View>
  );
}
