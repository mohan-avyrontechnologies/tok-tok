/**
 * One conversation.
 *
 * The send path is optimistic: the bubble appears the moment you press send,
 * carrying a client-minted ULID. The server echoes that same id back, so the
 * confirmation replaces the placeholder rather than appearing beside it —
 * `mergeMessages` is the single rule that decides, shared in spirit with the
 * web app so the two clients cannot disagree about which copy wins.
 *
 * The list is inverted. That is not a style choice: an inverted FlatList keeps
 * its scroll anchored to the newest message when the keyboard opens and when
 * a message arrives, which is what makes the thread behave the way every
 * other messaging app on the phone behaves.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  FlatList,
  Pressable,
  Text,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router';
import Animated, { FadeIn, FadeInDown } from 'react-native-reanimated';

import { AttachSheet, type Chosen } from '@/components/attach-sheet';
import { LocationBubble } from '@/components/location/location-bubble';
import { LocationShareSheet } from '@/components/location/share-sheet';
import { AttachmentView } from '@/components/attachments';
import { Composer } from '@/components/composer';
import { MessageLanguageActions } from '@/components/message-language';
import { VoiceSheet } from '@/components/voice-sheet';
import { Avatar, ConnectionBanner, Screen, Skeleton } from '@/components/ui';
import { api, errorMessage } from '@/lib/api';
import { messageTypeFor } from '@/lib/attachments';
import { useAuth } from '@/lib/auth';
import {
  conversationTitle,
  formatDayLabel,
  formatTime,
  highestSeq,
  mergeMessages,
  nothingLoaded,
  otherMember,
  resolve,
  shownFor,
  writeLoaded,
  type ConversationSummary,
  type Loaded,
  type Next,
  type PendingMessage,
} from '@/lib/chat';
import { useAppForeground } from '@/lib/foreground';
import { canRevise } from '@/lib/message-revision';
import { sameLanguage } from '@toktok/contracts';

import { CategoryLabel } from '@/components/category-label';
import { useSocket, useSocketEvent } from '@/lib/socket';
import { clearConversation } from '@/lib/shade';
import { renderSystemMessage } from '@/lib/system-messages';
import { useTheme, type as typeScale } from '@/lib/theme';
import { newId } from '@/lib/ulid';
import { UploadError, uploadAttachment } from '@/lib/upload';

/** How long a typing indicator survives without another ping. */
const TYPING_TTL_MS = 4000;

/**
 * The tab bar's content height, as `(app)/_layout.tsx` sets it.
 *
 * Repeated rather than imported because the layout does not export it, and
 * because the number this screen needs is "what is below me" — which happens
 * to equal the bar's height and is a different fact from the bar's own
 * styling. If the two ever disagree the symptom is a visible band, which is
 * how this was found in the first place.
 */
const TAB_BAR_HEIGHT = 56;

export default function Thread() {
  const theme = useTheme();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { user } = useAuth();
  const { emit, state, epoch } = useSocket();
  const { id } = useLocalSearchParams<{ id: string }>();

  /**
   * Everything loaded for one conversation, tagged with which one.
   *
   * ## Why the tag exists
   *
   * This screen is **not remounted** when you open a different chat. It is a
   * route in the tab navigator — `<Tabs.Screen name="thread/[id]" />` in
   * `(app)/_layout.tsx` — and a tab navigator keeps its screens mounted. So
   * `router.push` to another thread changes the `id` param on the *same*
   * component instance, with all of its state intact.
   *
   * The state was a bare `messages` array and `load()` merged each page into
   * it. Opening a second chat therefore merged that chat's page into the
   * first chat's messages, and the busiest conversation dominated every
   * thread: three different chats all showing the same eighty-seven
   * messages, while the chat list — a different screen, correctly remounted
   * — showed three correct previews. The read ticks differed per chat
   * because the conversation summary *was* replaced wholesale; only the
   * message list was merged.
   *
   * Keyed rather than cleared in an effect, because an effect runs after the
   * render: a reset there still paints the previous conversation's messages
   * for one frame. Derived from the tag, there is no such frame.
   */
  const [loaded, setLoaded] = useState<Loaded>(() => nothingLoaded(id));
  const [fetching, setFetching] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [peerTyping, setPeerTyping] = useState(false);
  /**
   * The assist switch while a tap is in flight, else null for "whatever the
   * server last said" — which lives on the conversation summary and so
   * resets itself when the conversation changes. An optimistic `boolean`
   * here kept the previous chat's answer for a frame: the same class of bug
   * as the messages, one control smaller.
   */
  const [assistPending, setAssistPending] = useState<boolean | null>(null);
  /**
   * The message currently being corrected, held here rather than in the
   * composer because the long-press that starts an edit happens in a bubble and
   * the input that finishes it is the composer — the two are siblings, so the
   * screen is the only place that can hold what they share.
   */
  const [editing, setEditing] = useState<{ id: string; body: string } | null>(null);
  /** Open attach sheet, upload in flight, and anything that went wrong with one. */
  const [attaching, setAttaching] = useState(false);
  /**
   * Whether the location sheet is up.
   *
   * Beside `attaching` rather than inside it: the two are different sheets
   * with different lifetimes — the attach one closes the moment something is
   * chosen, and this one stays while a permission is being asked for.
   */
  const [sharingLocation, setSharingLocation] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);

  const [online, setOnline] = useState<boolean | undefined>(undefined);
  const [speaking, setSpeaking] = useState(false);

  const typingTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const readSent = useRef(0);

  /**
   * What this render shows: the loaded data, but only when it belongs here.
   *
   * The line that fixes the bug. Everything below reads `messages`,
   * `conversation` and `hasMore` from this, so a conversation whose page has
   * not arrived yet shows nothing rather than somebody else's words.
   */
  const shown = shownFor(loaded, id);
  const { conversation, messages, hasMore } = shown;
  // Skeletons until this conversation has something, rather than an empty
  // thread: switching chats must not read as "no messages here".
  const loading = loaded.for !== id || (fetching && messages.length === 0);
  const assistOn = assistPending ?? Boolean(conversation?.assist_enabled);

  /**
   * Which conversation is on screen *now*, for code about to apply something
   * it asked for earlier.
   *
   * A request started in one chat can resolve after another is open — the
   * fetch does not know you moved. Without this, a slow page for the chat
   * you just left would land tagged with that chat and blank the thread you
   * are looking at until its own request arrived.
   */
  const live = useRef(id);
  useEffect(() => {
    live.current = id;
  }, [id]);

  /**
   * Change this conversation's loaded state, ignoring anything for another.
   *
   * `forId` is the conversation the caller was looking at when it started,
   * captured in its closure. Two things are refused: a change for a chat
   * that is no longer open, and a change applied on top of a different
   * chat's data — the second starts from nothing instead, which is what
   * merging across conversations should always have done.
   */
  const writeFor = useCallback((forId: string, change: (prev: Loaded) => Partial<Loaded>) => {
    setLoaded((prev) => {
      if (forId !== live.current) return prev;
      return writeLoaded(prev, forId, change);
    });
  }, []);

  // Same signatures the plain `useState` setters had, so every call site
  // below reads as it did — and now cannot write to the wrong conversation.
  const setMessages = useCallback(
    (next: Next<PendingMessage[]>) =>
      writeFor(id, (prev) => ({ messages: resolve(next, prev.messages) })),
    [id, writeFor],
  );
  const setConversation = useCallback(
    (next: Next<ConversationSummary | null>) =>
      writeFor(id, (prev) => ({ conversation: resolve(next, prev.conversation) })),
    [id, writeFor],
  );
  const setHasMore = useCallback(
    (next: Next<boolean>) => writeFor(id, (prev) => ({ hasMore: resolve(next, prev.hasMore) })),
    [id, writeFor],
  );

  /**
   * Everything else that belongs to one conversation and not the next.
   *
   * An effect is right for these, unlike for the messages: none can be acted
   * on before it runs, and none of them was being *shown* wrongly. `editing`
   * is the one that matters — a half-finished edit carried into another chat
   * would `PATCH` a message you are no longer looking at.
   */
  useEffect(() => {
    setEditing(null);
    setPeerTyping(false);
    setSendError(null);
    setOnline(undefined);
    setAssistPending(null);
    setAttaching(false);
    setSharingLocation(false);
    // Which sequence has been reported read. Per conversation: carrying a
    // high number into a quieter chat would mark nothing read there.
    readSent.current = 0;
  }, [id]);

  /**
   * Flip the switch, showing the new state immediately.
   *
   * Optimistic because the server's answer only confirms what was asked
   * for, and a toggle that waits a round trip to move reads as a tap that
   * did not register. The response is still applied — it is authoritative
   * for the case where `null` resolved to something other than expected.
   */
  const toggleAssist = useCallback(async () => {
    const next = !assistOn;
    setAssistPending(next);
    try {
      const result = await api.PUT('/v1/conversations/{conversation_id}/assist', {
        params: { path: { conversation_id: id } },
        body: { enabled: next },
      });
      if (result.data) setAssistPending(Boolean(result.data.assist_enabled));
      else setAssistPending(!next);
    } catch {
      setAssistPending(!next);
    }
  }, [assistOn, id]);

  const viewerId = user?.id ?? '';
  const title = conversation ? conversationTitle(conversation, viewerId) : '';
  const other = conversation ? otherMember(conversation, viewerId) : undefined;

  // --- loading -------------------------------------------------------------
  const load = useCallback(async () => {
    if (!id) return;
    try {
      const [details, page] = await Promise.all([
        api.GET('/v1/conversations/{conversation_id}', { params: { path: { conversation_id: id } } }),
        api.GET('/v1/conversations/{conversation_id}/messages', {
          params: { path: { conversation_id: id }, query: { limit: 40 } },
        }),
      ]);
      if (details.data) {
        const summary = details.data as ConversationSummary;
        // The server resolves the three-valued column into a yes or a no,
        // so the summary says what is actually happening rather than what
        // was stored — NULL reads as on, for a group as well as a direct
        // chat since 2026-10-28 — and `assistOn` is derived from it rather
        // than copied into a second state that could disagree.
        setConversation(summary);
      }
      if (page.data) {
        setMessages((current) => mergeMessages(current, page.data.messages as PendingMessage[]));
        setHasMore(page.data.has_more);
      }
    } catch {
      // Keep whatever is already rendered rather than blanking the thread.
    } finally {
      setFetching(false);
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load, epoch]);

  // And again whenever the app comes back, without waiting for the socket.
  //
  // This is the fifteen seconds. Delivery itself is fast — measured at 260 to
  // 520ms from a POST on one account to `message:new` on another's socket,
  // against production — but a thread that only re-fetched on `epoch` could
  // not show anything until the socket had reconnected, and the socket is cut
  // on purpose when the app is backgrounded. So somebody who read the push
  // notification and opened the app sat in front of an empty thread for as
  // long as the reconnect took, which against a cold free instance is
  // seconds. Indistinguishable, from the other side of the screen, from a
  // message still in transit.
  useAppForeground(() => {
    void load();
  });

  // Joining is only needed for a conversation created after this socket
  // connected; the server joins the rest at connect time. Harmless otherwise.
  useEffect(() => {
    if (!id || state !== 'connected') return;
    void emit('conversation:join', { conversation_id: id });
  }, [id, state, emit]);

  const loadOlder = useCallback(async () => {
    if (!id || loadingMore || !hasMore) return;
    const oldest = messages.find((m) => !m.pending);
    if (!oldest) return;

    setLoadingMore(true);
    try {
      const page = await api.GET('/v1/conversations/{conversation_id}/messages', {
        params: { path: { conversation_id: id }, query: { before_seq: oldest.seq, limit: 40 } },
      });
      if (page.data) {
        setMessages((current) => mergeMessages(current, page.data.messages as PendingMessage[]));
        setHasMore(page.data.has_more);
      }
    } catch {
      // Scrollback failing is recoverable by trying again; nothing to undo.
    } finally {
      setLoadingMore(false);
    }
  }, [id, loadingMore, hasMore, messages]);

  // --- live ----------------------------------------------------------------
  useSocketEvent('message:new', (payload) => {
    if (payload.conversation_id !== id) return;
    setMessages((current) => mergeMessages(current, [payload as unknown as PendingMessage]));
    if (payload.sender_id !== viewerId) setPeerTyping(false);
    // The push for this message is on its way to the shade, and the server
    // has no way to know the thread it is about is on screen. Clearing on
    // focus alone would leave it sitting there until the next time the chat
    // was opened, announcing a message that was read as it arrived.
    void clearConversation(id);
  });

  // The label, once the worker has decided. Its own event rather than a
  // `message:updated`, which carries the body and would blank the message
  // it is labelling.
  useSocketEvent('message:classified', (payload) => {
    if (payload.conversation_id !== id) return;
    setMessages((current) =>
      current.map((m) => (m.id === payload.id ? { ...m, category: payload.category } : m)),
    );
  });

  // The reader's own rendering, once the worker has made it. Its own event
  // rather than a `message:updated`, which carries the body — applying a
  // translation through that one would overwrite the original, and the
  // original is the record.
  //
  // Filtered on language here rather than on the server: the rendering goes
  // to the whole conversation because everyone who chose this language wants
  // the same text, and a client holding a different one simply drops it.
  useSocketEvent('message:translated', (payload) => {
    if (payload.conversation_id !== id) return;
    if (!sameLanguage(payload.language, user?.preferred_language)) return;
    setMessages((current) =>
      current.map((m) => (m.id === payload.id ? { ...m, translated_body: payload.text } : m)),
    );
  });

  useSocketEvent('message:updated', (payload) => {
    if (payload.conversation_id !== id) return;
    setMessages((current) =>
      current.map((m) =>
        m.id === payload.id
          ? {
              ...m,
              // Replaced rather than merged, which matters on a delete: the
              // server deliberately nulls the body, and `?? m.body` would keep
              // the text it just erased sitting in this app's memory. The web
              // handler has always done it this way.
              body: payload.body ?? null,
              deleted_at: payload.deleted_at ?? null,
              // Carried for the same reason the web carries it: without this the
              // bubble never says "edited", and a correction reads as though the
              // message was always worded that way.
              edited_at: payload.edited_at ?? null,
            }
          : m,
      ),
    );
  });

  useSocketEvent('receipt:update', (payload) => {
    if (payload.conversation_id !== id) return;
    setConversation((current) =>
      current
        ? {
            ...current,
            members: current.members.map((m) =>
              m.user_id === payload.user_id
                ? { ...m, last_read_seq: payload.last_read_seq ?? m.last_read_seq }
                : m,
            ),
          }
        : current,
    );
  });

  useSocketEvent('typing:start', (payload) => {
    if (payload.conversation_id !== id || payload.user_id === viewerId) return;
    setPeerTyping(true);
    if (typingTimer.current) clearTimeout(typingTimer.current);
    // Self-expiring: a "typing:stop" can be lost, and an indicator stuck on
    // for ever is worse than one that disappears a moment early.
    typingTimer.current = setTimeout(() => setPeerTyping(false), TYPING_TTL_MS);
  });

  useSocketEvent('typing:stop', (payload) => {
    if (payload.conversation_id !== id || payload.user_id === viewerId) return;
    setPeerTyping(false);
  });

  useSocketEvent('presence:update', (payload) => {
    if (other && payload.user_id === other.user_id) setOnline(payload.status === 'online');
  });

  // Reading the thread is what makes its notifications false, so this goes
  // with the read receipt rather than with the load: on focus, not on mount,
  // because coming back from a photo or the profile screen is also reading
  // it, and anything that arrived in between is about a chat now open.
  useFocusEffect(
    useCallback(() => {
      if (id) void clearConversation(id);
    }, [id]),
  );

  // --- read receipts -------------------------------------------------------
  // Advance the watermark when the newest message is on screen. Receipts move
  // a watermark rather than naming each message, so this is one event however
  // far behind the reader was.
  useEffect(() => {
    if (!id || state !== 'connected') return;
    const top = highestSeq(messages);
    if (top > 0 && top > readSent.current) {
      readSent.current = top;
      void emit('message:read', { conversation_id: id, last_read_seq: top });
    }
  }, [messages, id, state, emit]);

  // --- sending -------------------------------------------------------------
  const send = useCallback(
    async (body: string) => {
      if (!id || !user) return;
      const messageId = newId();

      const optimistic: PendingMessage = {
        id: messageId,
        conversation_id: id,
        sender_id: user.id,
        seq: 0,
        type: 'text',
        body,
        reply_to_id: null,
        created_at: new Date().toISOString(),
        edited_at: null,
        deleted_at: null,
        meta: {},
        attachments: [],
        voice: null,
        pending: true,
      };
      setMessages((current) => mergeMessages(current, [optimistic]));

      const ack = await emit('message:send', {
        id: messageId,
        conversation_id: id,
        type: 'text',
        body,
        reply_to_id: null,
        // `attachments`, not `attachment_ids`. The socket handler reads
        // `data.get("attachments")` and validates each entry as an
        // `AttachmentRef`; the old key was a field nothing on the server has
        // ever looked at. Harmless while it was always empty, and a silent way
        // to drop a file the moment it was not.
        attachments: [],
      });

      if (ack.ok && ack.data) {
        setMessages((current) =>
          mergeMessages(current, [{ ...(ack.data as PendingMessage), pending: false }]),
        );
      } else {
        // Marked failed rather than removed: the text the person wrote is
        // still theirs, and a retry reuses the same id.
        setMessages((current) =>
          current.map((m) => (m.id === messageId ? { ...m, pending: false, failed: true } : m)),
        );
      }
    },
    [id, user, emit],
  );

  const notifyTyping = useCallback(() => {
    if (!id || state !== 'connected') return;
    void emit('typing:ping', { conversation_id: id });
  }, [id, state, emit]);

  /**
   * Upload a chosen file, then send the message that names it.
   *
   * ## No optimistic bubble
   *
   * Unlike `send`, which puts the text on screen before the server has it. The
   * wait here is the upload, and by the time there is a storage key to send the
   * waiting is over — a placeholder would appear and be replaced inside the same
   * blink. The composer shows the upload instead, which is where the person is
   * already looking.
   *
   * ## Socket first, then HTTP, on the same id
   *
   * The same two-path shape the web uses. The id is minted here and reused by
   * the fallback, so a socket that accepted the message and then failed to
   * acknowledge it cannot produce the file twice — the server treats the second
   * arrival as the same message.
   */
  const sendFile = useCallback(
    async (chosen: Chosen) => {
      if (!id) return;
      setUploading(true);
      setSendError(null);
      try {
        const uploaded = await uploadAttachment(id, {
          uri: chosen.uri,
          mimeType: chosen.mimeType,
          name: chosen.name,
          size: chosen.size,
        });

        const messageId = newId();
        const messageType = messageTypeFor(uploaded.kind, Boolean(chosen.voice));
        const attachments = [
          { storage_key: uploaded.storageKey, original_filename: uploaded.filename },
        ];
        const voice = chosen.voice
          ? { duration_ms: chosen.voice.durationMs, waveform_peaks: chosen.voice.peaks }
          : null;

        const ack = await emit('message:send', {
          id: messageId,
          conversation_id: id,
          type: messageType,
          attachments,
          voice,
        });

        if (ack.ok && ack.data) {
          setMessages((current) =>
            mergeMessages(current, [{ ...(ack.data as PendingMessage), pending: false }]),
          );
          return;
        }

        const { data, error: failed } = await api.POST(
          '/v1/conversations/{conversation_id}/messages',
          {
            params: { path: { conversation_id: id } },
            body: { id: messageId, type: messageType, attachments, voice },
          },
        );
        if (failed || !data) {
          setSendError(errorMessage(failed, 'That file did not send.'));
          return;
        }
        setMessages((current) =>
          mergeMessages(current, [{ ...(data as PendingMessage), pending: false }]),
        );
      } catch (cause) {
        // `UploadError` already carries a sentence worth showing — it is the
        // only thing `uploadAttachment` throws deliberately.
        setSendError(
          cause instanceof UploadError ? cause.message : 'That file could not be sent.',
        );
      } finally {
        setUploading(false);
      }
    },
    [id, emit],
  );

  /**
   * Save a correction.
   *
   * Over HTTP rather than the socket, because `PATCH /v1/messages/{id}` is
   * where the rule lives and there is no `message:edit` event to send. Nothing
   * is updated locally: the server broadcasts `message:updated`, which the
   * handler above already merges, so an edit made here and an edit made from
   * the web arrive by exactly the same path.
   */
  const saveEdit = useCallback(async (messageId: string, body: string) => {
    const { error } = await api.PATCH('/v1/messages/{message_id}', {
      params: { path: { message_id: messageId } },
      body: { body },
    });
    if (error) {
      // Left in the editor on purpose. The bubble still shows the old words,
      // which is the truth — the edit did not happen — and the composer still
      // holds the new ones, so a retry is one tap rather than retyping.
      Alert.alert('Could not save that edit', errorMessage(error, 'Try again in a moment.'));
      return;
    }
    // Closing the editor is what empties the input; see the composer's effect.
    setEditing(null);
  }, []);

  /**
   * Withdraw a message, after asking.
   *
   * A soft delete is reversible in the database and irreversible to the reader:
   * the other person may already have seen it, and the bubble becomes "This
   * message was deleted" for both of them. On a phone that is one stray
   * long-press away, so it asks first — and `Alert` is the right weight here,
   * unlike on the web, because there is no hover state to make a two-step
   * inline confirmation discoverable.
   */
  const confirmDelete = useCallback((messageId: string) => {
    Alert.alert(
      'Delete this message?',
      'It will be removed for everybody in this conversation.',
      [
        { text: 'Cancel', style: 'cancel' },
        {
          text: 'Delete',
          style: 'destructive',
          onPress: () => {
            void (async () => {
              const { error } = await api.DELETE('/v1/messages/{message_id}', {
                params: { path: { message_id: messageId } },
              });
              if (error) {
                Alert.alert(
                  'Could not delete that',
                  errorMessage(error, 'Try again in a moment.'),
                );
              }
            })();
          },
        },
      ],
      { cancelable: true },
    );
  }, []);

  // --- rendering -----------------------------------------------------------
  /**
   * Newest first, because the list is inverted. Day separators are attached
   * to the row that opens a day, computed here so the row component stays
   * a pure function of its own props.
   */
  const rows = useMemo(() => {
    const ordered = [...messages].reverse();
    return ordered.map((message, index) => {
      const older = ordered[index + 1];
      const newDay =
        !older || new Date(older.created_at).toDateString() !== new Date(message.created_at).toDateString();
      const previousSameSender = older?.sender_id === message.sender_id && !newDay;
      return { message, dayLabel: newDay ? formatDayLabel(message.created_at) : null, grouped: previousSameSender };
    });
  }, [messages]);

  /**
   * Names for system messages.
   *
   * Built from the member list, so somebody removed from the group no longer
   * resolves — which is why `renderSystemMessage` falls back to "Someone"
   * rather than rendering a blank. The message about their removal outlives
   * their membership, and that is the one case where a name is unavailable.
   */
  const memberName = useCallback(
    (id: string | undefined) =>
      conversation?.members.find((m) => m.user_id === id)?.display_name ?? 'Someone',
    [conversation],
  );

  /** The language these events are narrated in — see `lib/system-messages.ts`. */
  const language = user?.preferred_language ?? 'en-IN';

  const isGroup = conversation?.type === 'group';

  const lastReadByOthers = useMemo(() => {
    if (!conversation) return 0;
    const others = conversation.members.filter((m) => m.user_id !== viewerId);
    if (others.length === 0) return 0;
    return Math.max(...others.map((m) => m.last_read_seq));
  }, [conversation, viewerId]);

  return (
    <Screen>
      {/* Header */}
      <View
        style={{
          paddingTop: insets.top + theme.space[2],
          paddingBottom: theme.space[3],
          paddingHorizontal: theme.space[3],
          flexDirection: 'row',
          alignItems: 'center',
          gap: theme.space[3],
          backgroundColor: theme.color.surface,
          borderBottomWidth: 1,
          borderBottomColor: theme.color.ruleSoft,
        }}
      >
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Back"
          onPress={() => router.back()}
          hitSlop={12}
          style={{ width: 40, height: 40, alignItems: 'center', justifyContent: 'center' }}
        >
          <Text style={{ fontSize: 26, color: theme.color.accentInk, marginTop: -3 }}>‹</Text>
        </Pressable>

        {loading ? (
          <Skeleton width={140} height={16} />
        ) : (
          <>
            {/* For a group the whole identity block opens the group screen,
                which is the phone convention and gives a comfortably large
                target. For a direct conversation there is nothing behind it, so
                it stays inert rather than offering a tap that does nothing. */}
            <Pressable
              accessibilityRole={isGroup ? 'button' : undefined}
              accessibilityLabel={isGroup ? `${title}. Group details.` : undefined}
              accessibilityHint={isGroup ? 'Opens members and settings' : undefined}
              disabled={!isGroup}
              onPress={() => router.push(`/(app)/group/${id}` as never)}
              style={{
                flex: 1,
                flexDirection: 'row',
                alignItems: 'center',
                gap: theme.space[3],
              }}
            >
              <Avatar name={title} size={36} online={online} />
              <View style={{ flex: 1 }}>
                <Text numberOfLines={1} style={[typeScale.bodyMedium, { color: theme.color.ink }]}>
                  {title}
                </Text>
                {peerTyping ? (
                  <Animated.Text
                    entering={FadeIn.duration(160)}
                    style={[typeScale.caption, { color: theme.color.accentInk }]}
                  >
                    typing…
                  </Animated.Text>
                ) : online ? (
                  <Text style={[typeScale.caption, { color: theme.color.presence }]}>Online</Text>
                ) : isGroup ? (
                  // Doubles as the hint that this row is tappable: a member
                  // count is the thing somebody wants from a group header, and
                  // seeing it invites the tap that shows the rest.
                  <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
                    {conversation?.members.length ?? 0}{' '}
                    {conversation?.members.length === 1 ? 'member' : 'members'}
                  </Text>
                ) : null}
              </View>
            </Pressable>

            {/* Whether Tok-Tok reads this conversation for commitments.
                In the header rather than behind a menu: it decides what
                happens to these messages, and a setting that does that
                should be visible from the conversation it applies to. */}
            <Pressable
              accessibilityRole="switch"
              accessibilityState={{ checked: assistOn }}
              accessibilityLabel={
                assistOn
                  ? 'Tok-Tok is reading this chat for reminders. Turn off.'
                  : 'Tok-Tok is not reading this chat. Turn on.'
              }
              onPress={() => void toggleAssist()}
              hitSlop={10}
              style={{
                paddingHorizontal: 10,
                paddingVertical: 5,
                borderRadius: 999,
                borderWidth: 1,
                borderColor: assistOn ? theme.color.accent : theme.color.rule,
                backgroundColor: assistOn ? theme.color.accentWash : 'transparent',
              }}
            >
              <Text
                style={[
                  typeScale.caption,
                  {
                    fontSize: 10,
                    color: assistOn ? theme.color.accent : theme.color.inkSoft,
                    fontWeight: '600',
                  },
                ]}
              >
                {assistOn ? 'Assist on' : 'Assist off'}
              </Text>
            </Pressable>
          </>
        )}
      </View>

      <ConnectionBanner state={state} />

      {/* A plain column. The composer clears the keyboard itself now — see
          `lib/keyboard.ts` — and it shrinks this list as it grows, which is
          what the resizing window used to do before edge-to-edge made it stop.

          This was a `KeyboardAvoidingView` passed `undefined` on Android,
          which avoids nothing: RN renders a plain `View` when there is no
          behavior. It worked for as long as the window was being resized
          underneath it, and when that stopped, the composer went behind the
          keys. Removed rather than given a behavior, because two things
          applying the same keyboard height is the same bug with twice the
          padding. */}
      <View style={{ flex: 1 }}>
        {loading ? (
          <BubbleSkeletons />
        ) : (
          <FlatList
            data={rows}
            inverted
            keyExtractor={(row) => row.message.id}
            keyboardDismissMode="interactive"
            contentContainerStyle={{ paddingVertical: theme.space[4], paddingHorizontal: theme.space[4] }}
            onEndReached={() => void loadOlder()}
            onEndReachedThreshold={0.4}
            ListFooterComponent={
              loadingMore ? (
                <View style={{ paddingVertical: theme.space[4] }}>
                  <ActivityIndicator color={theme.color.accent} />
                </View>
              ) : null
            }
            renderItem={({ item }) => (
              item.message.type === 'system' ? (
                <SystemRow
                  text={renderSystemMessage(item.message, memberName, language)}
                  dayLabel={item.dayLabel}
                />
              ) : (
                <Bubble
                  message={item.message}
                  mine={item.message.sender_id === viewerId}
                  grouped={item.grouped}
                  dayLabel={item.dayLabel}
                  readByOthers={item.message.seq > 0 && item.message.seq <= lastReadByOthers}
                  onEdit={(message) => setEditing({ id: message.id, body: message.body ?? '' })}
                  onDelete={confirmDelete}
                />
              )
            )}
          />
        )}

        {/* Why a file failed, above the composer rather than in an Alert: the
            person is mid-conversation, and a modal for "that PDF is too large"
            interrupts more than the information is worth. */}
        {sendError && (
          <Pressable onPress={() => setSendError(null)} accessibilityRole="alert">
            <Text
              style={[
                typeScale.caption,
                {
                  color: theme.color.danger,
                  paddingHorizontal: theme.space[5],
                  paddingBottom: theme.space[2],
                },
              ]}
            >
              {sendError} Tap to dismiss.
            </Text>
          </Pressable>
        )}

        <Composer
          onSend={send}
          onTyping={notifyTyping}
          onVoice={() => setSpeaking(true)}
          editing={editing}
          onSaveEdit={saveEdit}
          onCancelEdit={() => setEditing(null)}
          onAttach={() => setAttaching(true)}
          uploading={uploading}
          // What the tab bar below already clears. Without this the composer
          // pads for the gesture area a second time — the empty band between
          // the message box and the bar — and with the keyboard up it lifts
          // the input a tab bar's height too high. The height is the
          // navigator's own: `TAB_CONTENT_HEIGHT + insets.bottom`.
          clears={TAB_BAR_HEIGHT + insets.bottom}
        />
      </View>

      {/* Addressed to *this* conversation, because that is what being in it
          means.

          It used to run the routing model and then ask "who is this for"
          while the thread with that person's name on it was the screen
          underneath — a question whose answer was already on display. Worse,
          routing is the slow half: a second model call, seconds long, for a
          decision nobody needed.

          So from here the transcript is sent straight to this conversation.
          The question is still asked from the Chats list, where there is
          genuinely nothing to infer from. */}
      {speaking && (
        <VoiceSheet
          onClose={() => setSpeaking(false)}
          onDelivered={() => void load()}
          destination={{
            // The same `send` the typed composer uses, so a spoken message
            // takes the optimistic path, the retry and the error handling
            // that one already has rather than a second copy of them.
            send: send,
            label: title || 'this chat',
          }}
        />
      )}

      {/* Closed before the upload starts, not after it finishes. The sheet's
          job ends once something has been chosen, and holding it open over an
          upload would trap the person behind a scrim for as long as their
          connection took. The composer carries the progress instead. */}
      {attaching && (
        <AttachSheet
          onClose={() => setAttaching(false)}
          onChosen={(chosen) => {
            setAttaching(false);
            void sendFile(chosen);
          }}
          onLocation={() => setSharingLocation(true)}
        />
      )}

      {/* Its own sheet rather than a branch inside the attach one: the
          flow behind it asks for a permission and may put two
          full-screen disclosures up, which is not something a sheet
          about files should be able to do. */}
      {sharingLocation && id && (
        <LocationShareSheet
          conversationId={id}
          onClose={() => setSharingLocation(false)}
          onShared={() => setSharingLocation(false)}
        />
      )}
    </Screen>
  );
}

function Bubble({
  message,
  mine,
  grouped,
  dayLabel,
  readByOthers,
  onEdit,
  onDelete,
}: {
  message: PendingMessage;
  mine: boolean;
  grouped: boolean;
  dayLabel: string | null;
  readByOthers: boolean;
  onEdit: (message: PendingMessage) => void;
  onDelete: (messageId: string) => void;
}) {
  const theme = useTheme();
  const deleted = Boolean(message.deleted_at);
  // Long-press is the phone's convention for "what can I do with this one",
  // and it costs no screen space — there is no hover here to reveal a toolbar
  // on, and a visible row of controls under every bubble you sent would be
  // louder than the messages.
  const revisable = canRevise(message, mine);
  // Held on the bubble rather than in the thread's message list: a translation
  // asked for by hand is per-reader and per-glance, not a property of the
  // message, and putting it in the list would mean a refetch silently
  // discarding what somebody asked for.
  const [translation, setTranslation] = useState<string | null>(null);
  // Whether this reader has asked to see the words as they were written.
  // Per-bubble and not remembered: "show me the original of this one" is a
  // glance, not a setting, and a thread that stayed in the sender's language
  // because of one tap ten minutes ago would be a worse answer than either.
  const [original, setOriginal] = useState(false);

  // What the server rendered for this reader, in the language they chose.
  // Absent for three reasons that all mean "show what was written": the
  // message is already in their language, nobody declared what it was written
  // in, or the translation has not landed yet — which is the common case for
  // a second after a message arrives, and exactly why nothing waits for it.
  const rendered = message.translated_body ?? null;

  // What the person actually said, which is not always `body`.
  //
  // A spoken message is stored canonically in English so every language is
  // produced from one agreed text — so for those, `body` is itself a
  // rendering and the real sentence is `original_body`. For a typed message
  // there is no such distinction and `body` is the original.
  const spoken = message.original_body ?? message.body ?? '';
  const shown = original ? spoken : (translation ?? rendered ?? message.body ?? '');
  // Only worth offering when there is something different to show. A
  // rendering identical to the original is a tap that appears to do nothing.
  const hasOtherWording = shown !== spoken;

  /**
   * What a long press offers.
   *
   * An `Alert` rather than a bottom sheet: two choices do not need a new
   * surface, and this is the same control the delete confirmation uses, so the
   * whole interaction stays in one visual language.
   */
  function offerActions() {
    if (!revisable) return;
    // The text is quoted back because a long press in a dense thread is easy to
    // land on the wrong bubble, and the next tap may be Delete. Truncated so a
    // long message cannot push the buttons off a small screen.
    const quoted = message.body ?? '';
    Alert.alert(
      'Your message',
      quoted.length > 120 ? `${quoted.slice(0, 120)}…` : quoted,
      [
        { text: 'Edit', onPress: () => onEdit(message) },
        { text: 'Delete', style: 'destructive', onPress: () => onDelete(message.id) },
        { text: 'Cancel', style: 'cancel' },
      ],
      { cancelable: true },
    );
  }

  return (
    <View>
      {/* Inverted list: the separator renders below its row in tree order,
          which is above it on screen. */}
      <Animated.View entering={FadeInDown.duration(200).springify().damping(30)}>
        <View
          style={{
            alignSelf: mine ? 'flex-end' : 'flex-start',
            maxWidth: '82%',
            marginTop: grouped ? 2 : theme.space[3],
          }}
        >
          <Pressable
            onLongPress={offerActions}
            // Without this the whole bubble reports itself as a button to
            // TalkBack even when there is nothing to do with it.
            accessibilityRole={revisable ? 'button' : undefined}
            accessibilityHint={revisable ? 'Long press to edit or delete' : undefined}
            style={{
              backgroundColor: mine ? theme.color.bubbleSelf : theme.color.bubbleOther,
              borderRadius: theme.radius.bubble,
              // The corner nearest the speaker is squared off, which is what
              // makes a run of grouped bubbles read as one utterance.
              borderBottomRightRadius: mine && !grouped ? 4 : theme.radius.bubble,
              borderBottomLeftRadius: !mine && !grouped ? 4 : theme.radius.bubble,
              paddingHorizontal: theme.space[4],
              paddingVertical: theme.space[3],
              borderWidth: mine ? 0 : 1,
              borderColor: theme.color.ruleSoft,
              opacity: message.pending ? 0.65 : 1,
            }}
          >
            {/* The text, when there is any. An attachment-only message has an
                empty body, and an empty `Text` still takes a line's height —
                which under a picture reads as a gap somebody left by mistake. */}
            {(deleted || shown.length > 0) && (
              <Text
                style={[
                  typeScale.body,
                  {
                    color: deleted ? theme.color.inkSoft : theme.color.ink,
                    fontStyle: deleted ? 'italic' : 'normal',
                  },
                ]}
              >
                {deleted ? 'This message was deleted' : shown}
              </Text>
            )}

            {/* A shared location. Its own branch rather than an attachment,
                because there is no file: the coordinates live in a share row
                hanging off this message, and the bubble fetches them itself.
                Hidden once deleted for the same reason the files are. */}
            {!deleted && message.type === 'location' && (
              <LocationBubble messageId={message.id} mine={mine} />
            )}

            {/* The files. Hidden once deleted: the server purges the bytes on
                delete so the links would 404, and showing a picture frame for
                something withdrawn would contradict the line above. */}
            {!deleted &&
              (message.attachments ?? []).map((attachment) => (
                <AttachmentView
                  key={attachment.id}
                  attachment={attachment}
                  voice={message.voice}
                  mine={mine}
                />
              ))}

            {/* The words as they were written, one tap away. Shown only when
                there is a difference to show — a rendering identical to the
                original makes this a control that appears to do nothing. */}
            {!mine && !deleted && hasOtherWording && (
              <Pressable
                onPress={() => setOriginal((value) => !value)}
                hitSlop={8}
                style={{ marginTop: 4 }}
              >
                <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
                  {original ? 'Show translation' : 'Show original'}
                </Text>
              </Pressable>
            )}

            {/* Only on somebody else's text, and only once it has really been
                sent. Translating your own message is a round trip to read back
                what you just typed, and a pending bubble has no server-side id
                to translate yet. */}
            {!mine && !deleted && !message.pending && (message.body ?? '').trim().length > 0 && (
              <MessageLanguageActions
                messageId={message.id}
                translation={translation}
                onTranslated={setTranslation}
                onClear={() => setTranslation(null)}
              />
            )}

            {/* What Tok-Tok noticed, on the message that caused it.
                Visible to both people on purpose: a promise tracked on one
                person's phone and invisible on the other's is the
                surveillance version of this feature. */}
            {message.assist && (
              <View
                style={{
                  flexDirection: 'row',
                  alignItems: 'center',
                  gap: 5,
                  marginTop: 6,
                  paddingTop: 6,
                  borderTopWidth: 1,
                  borderTopColor: theme.color.ruleSoft,
                }}
              >
                <Text style={{ fontSize: 11, color: theme.color.accent }}>
                  {message.assist.kind === 'promise' ? '\u25F7' : '\u21A9'}
                </Text>
                <Text
                  style={[
                    typeScale.caption,
                    { color: theme.color.inkSoft, fontSize: 11, flexShrink: 1 },
                  ]}
                >
                  {message.assist.kind === 'promise'
                    ? `Tracking this promise about ${message.assist.summary}`
                    : `Waiting on a reply about ${message.assist.summary}`}
                </Text>
              </View>
            )}
            <View
              style={{
                flexDirection: 'row',
                alignItems: 'center',
                gap: 4,
                alignSelf: 'flex-end',
                marginTop: 2,
              }}
            >
              {/* Beside the timestamp rather than above the words: it
                  describes the message, it is not part of it, and a label
                  that pushes the text down changes how a thread reads. */}
              <CategoryLabel category={message.category} />
              <Text style={[typeScale.caption, { color: theme.color.inkSoft, fontSize: 10 }]}>
                {formatTime(message.created_at)}
              </Text>
              {/* The web bubble has said this since the endpoint existed. A
                  correction that leaves no trace reads as though the message was
                  always worded that way, which is the one thing an edit must
                  not be able to do. */}
              {message.edited_at && !deleted && (
                <Text style={[typeScale.caption, { color: theme.color.inkSoft, fontSize: 10 }]}>
                  edited
                </Text>
              )}
              {mine && (
                <Text
                  style={{
                    fontSize: 11,
                    color: message.failed
                      ? theme.color.danger
                      : readByOthers
                        ? theme.color.presence
                        : theme.color.inkSoft,
                  }}
                >
                  {/* One glyph per state, so the whole delivery story is a
                      single character: sending, sent, read, failed. */}
                  {message.failed ? '!' : message.pending ? '○' : readByOthers ? '✓✓' : '✓'}
                </Text>
              )}
            </View>
          </Pressable>
        </View>
      </Animated.View>

      {dayLabel && (
        <View style={{ alignItems: 'center', paddingVertical: theme.space[4] }}>
          <Text
            style={[
              typeScale.caption,
              {
                color: theme.color.inkSoft,
                textTransform: 'uppercase',
                letterSpacing: 0.8,
              },
            ]}
          >
            {dayLabel}
          </Text>
        </View>
      )}
    </View>
  );
}

/**
 * Something that happened to the conversation rather than in it.
 *
 * Centred, small and unattributed, because it is not anybody's utterance — it
 * is the timeline describing itself. Before this existed a system message
 * rendered as an ordinary bubble with no text in it, since the server writes
 * `body: null` and puts the whole event in `meta`.
 *
 * An empty `text` draws only the day separator: `renderSystemMessage` returns ''
 * for an event this build does not recognise, and a blank line is the right
 * amount of space to give something it cannot describe.
 */
function SystemRow({ text, dayLabel }: { text: string; dayLabel: string | null }) {
  const theme = useTheme();
  return (
    <View>
      {text.length > 0 && (
        <Animated.View entering={FadeIn.duration(200)}>
          <Text
            style={[
              typeScale.caption,
              {
                color: theme.color.inkSoft,
                textAlign: 'center',
                paddingVertical: theme.space[2],
                paddingHorizontal: theme.space[5],
              },
            ]}
          >
            {text}
          </Text>
        </Animated.View>
      )}

      {/* Below the row in tree order, which is above it on screen — the list is
          inverted. Same arrangement as `Bubble`. */}
      {dayLabel && (
        <View style={{ alignItems: 'center', paddingVertical: theme.space[4] }}>
          <Text
            style={[
              typeScale.caption,
              {
                color: theme.color.inkSoft,
                textTransform: 'uppercase',
                letterSpacing: 0.8,
              },
            ]}
          >
            {dayLabel}
          </Text>
        </View>
      )}
    </View>
  );
}

function BubbleSkeletons() {
  const theme = useTheme();
  const widths = [62, 44, 76, 38, 58] as const;
  return (
    <View style={{ flex: 1, padding: theme.space[4], gap: theme.space[3], justifyContent: 'flex-end' }}>
      {widths.map((width, index) => (
        <View key={index} style={{ alignSelf: index % 2 === 0 ? 'flex-start' : 'flex-end' }}>
          <Skeleton
            width={`${width}%` as `${number}%`}
            height={40}
            radius={theme.radius.bubble}
            style={{ minWidth: 120 }}
          />
        </View>
      ))}
    </View>
  );
}
