"use client";

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from "react";

import { sameLanguage } from "@toktok/contracts";

import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import {
  formatDayLabel,
  formatTime,
  highestSeq,
  mergeMessages,
  nothingLoaded,
  readBy,
  shownFor,
  writeLoaded,
  type ConversationSummary,
  type Loaded,
  type PendingMessage,
} from "@/lib/chat";
import { CategoryLabel } from "@/components/chat/category-label";
import { AttachmentView } from "@/components/chat/attachments";
import { Composer, type OutgoingFile } from "@/components/chat/composer";
import { useI18n, useT } from "@/lib/i18n";
import { MessageActions } from "@/components/chat/message-actions";
import { MessageLanguageActions } from "@/components/chat/message-language";
import { useSocket, useSocketEvent } from "@/lib/socket";
import { renderSystemMessage } from "@/lib/system-messages";
import { newId } from "@/lib/ulid";

const TYPING_IDLE_MS = 2500;

export function Thread({
  conversation,
  onActivity,
  onOpenGroup,
}: {
  conversation: ConversationSummary;
  onActivity: () => void;
  onOpenGroup?: () => void;
}) {
  const { user } = useAuth();
  const t = useT();
  // One source for the reader's language: system messages render through the
  // same value the rest of the interface does.
  const { language } = useI18n();
  const { emit, epoch, state } = useSocket();
  // Per-message translations the reader asked for. Kept in the view, not
  // the message: the sender's words are unchanged for everyone else.
  const [translations, setTranslations] = useState<Record<string, string>>({});

  /**
   * The loaded messages, tagged with the conversation they are from.
   *
   * This component is not remounted when another chat is selected — it is
   * the same instance with a different `conversation` prop — so an untagged
   * array here is the previous chat's messages waiting to be merged into the
   * next one's. See `Loaded` in `lib/chat.ts`.
   */
  const [loaded, setLoaded] = useState<Loaded>(() => nothingLoaded(conversation.id));
  const [error, setError] = useState<string | null>(null);
  const [typingUsers, setTypingUsers] = useState<Record<string, number>>({});
  const [loading, setLoading] = useState(true);

  const bottom = useRef<HTMLDivElement>(null);
  const typingSentAt = useRef(0);
  const conversationId = conversation.id;
  const viewerId = user?.id ?? "";

  /** What this render may show: nothing, until this chat's page arrives. */
  const messages = shownFor(loaded, conversationId).messages;

  /**
   * Change this conversation's messages, ignoring anything for another.
   *
   * Same signature `setMessages` had, so the call sites below read as they
   * did — and now cannot write into the wrong conversation.
   */
  const setMessages = useCallback(
    (update: (current: PendingMessage[]) => PendingMessage[]) => {
      setLoaded((prev) =>
        writeLoaded(prev, conversationId, (base) => ({
          messages: update(base.messages),
        })),
      );
    },
    [conversationId],
  );

  const members = useMemo(
    () => Object.fromEntries(conversation.members.map((m) => [m.user_id, m])),
    [conversation.members],
  );

  // --- loading and resync ---------------------------------------------
  // Keyed on `epoch` as well as the conversation: every reconnect re-runs
  // this, which is exactly the "catch up on what I missed" path. Nothing
  // clever is needed because history and live delivery merge by id.
  useEffect(() => {
    let cancelled = false;
    setLoading(true);

    void (async () => {
      const { data, error: failure } = await api.GET(
        "/v1/conversations/{conversation_id}/messages",
        {
          params: {
            path: { conversation_id: conversationId },
            query: { limit: 100 },
          },
        },
      );
      if (cancelled) return;
      if (failure || !data) {
        setError(errorMessage(failure, "Could not load this conversation."));
        setLoading(false);
        return;
      }
      setMessages((current) => mergeMessages(current, data.messages));
      setLoading(false);
    })();

    return () => {
      cancelled = true;
    };
  }, [conversationId, epoch]);

  // --- live delivery ---------------------------------------------------
  useSocketEvent("message:new", (payload) => {
    if (payload.conversation_id !== conversationId) return;
    setMessages((current) =>
      mergeMessages(current, [payload as PendingMessage]),
    );
    onActivity();
    // The sender stopped typing by definition once the message arrived.
    setTypingUsers((current) => {
      const { [payload.sender_id ?? ""]: _removed, ...rest } = current;
      return rest;
    });
  });

  // The label, once the worker has decided on one. Its own event rather
  // than a `message:updated`, which carries the body and would blank the
  // message it is labelling.
  useSocketEvent("message:classified", (payload) => {
    if (payload.conversation_id !== conversationId) return;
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
  useSocketEvent("message:translated", (payload) => {
    if (payload.conversation_id !== conversationId) return;
    if (!sameLanguage(payload.language, language)) return;
    setMessages((current) =>
      current.map((m) => (m.id === payload.id ? { ...m, translated_body: payload.text } : m)),
    );
  });

  useSocketEvent("message:updated", (payload) => {
    if (payload.conversation_id !== conversationId) return;
    setMessages((current) =>
      current.map((m) =>
        m.id === payload.id
          ? {
              ...m,
              body: payload.body ?? null,
              edited_at: payload.edited_at ?? null,
              deleted_at: payload.deleted_at ?? null,
            }
          : m,
      ),
    );
  });

  useSocketEvent("typing:start", (payload) => {
    if (
      payload.conversation_id !== conversationId ||
      payload.user_id === viewerId
    )
      return;
    setTypingUsers((current) => ({
      ...current,
      [payload.user_id]: Date.now(),
    }));
  });

  useSocketEvent("typing:stop", (payload) => {
    if (payload.conversation_id !== conversationId) return;
    setTypingUsers((current) => {
      const { [payload.user_id]: _removed, ...rest } = current;
      return rest;
    });
  });

  // A typing indicator with no expiry sticks forever when someone closes
  // their laptop mid-sentence.
  useEffect(() => {
    if (Object.keys(typingUsers).length === 0) return;
    const timer = setInterval(() => {
      const cutoff = Date.now() - TYPING_IDLE_MS * 2;
      setTypingUsers((current) =>
        Object.fromEntries(
          Object.entries(current).filter(([, at]) => at > cutoff),
        ),
      );
    }, 1000);
    return () => clearInterval(timer);
  }, [typingUsers]);

  // --- read receipts ---------------------------------------------------
  const lastSeq = highestSeq(messages);
  useEffect(() => {
    if (lastSeq === 0 || state !== "connected") return;
    void emit("message:read", {
      conversation_id: conversationId,
      last_read_seq: lastSeq,
    });
  }, [lastSeq, conversationId, emit, state]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages.length]);

  // --- sending ---------------------------------------------------------
  const send = useCallback(
    async (body: string, existingId?: string) => {
      const id = existingId ?? newId();
      const optimistic: PendingMessage = {
        id,
        conversation_id: conversationId,
        sender_id: viewerId,
        seq: 0,
        type: "text",
        body,
        reply_to_id: null,
        created_at: new Date().toISOString(),
        edited_at: null,
        deleted_at: null,
        pending: true,
      };
      setMessages((current) => mergeMessages(current, [optimistic]));

      // The same id over the socket or over HTTP: send is idempotent, so a
      // retry down either path cannot produce a second message.
      const ack = await emit("message:send", {
        id,
        conversation_id: conversationId,
        type: "text",
        body,
        // `attachments`, which is what the socket handler actually reads.
        // This was `attachment_ids` — a field no server code has ever looked
        // at, and the reason the file path below had to cast its payload away.
        attachments: [],
      });

      if (ack.ok && ack.data) {
        setMessages((current) =>
          mergeMessages(current, [
            { ...(ack.data as PendingMessage), pending: false },
          ]),
        );
        onActivity();
        return;
      }

      // Socket unavailable or the ack was lost — fall back to HTTP with the
      // same id.
      const { data, error: failure } = await api.POST(
        "/v1/conversations/{conversation_id}/messages",
        {
          params: { path: { conversation_id: conversationId } },
          body: { id, body, type: "text" },
        },
      );

      if (failure || !data) {
        setMessages((current) =>
          current.map((m) =>
            m.id === id ? { ...m, pending: false, failed: true } : m,
          ),
        );
        setError(
          errorMessage(failure, ack.message ?? "That message did not send."),
        );
        return;
      }

      setMessages((current) =>
        mergeMessages(current, [{ ...data, pending: false }]),
      );
      onActivity();
    },
    [conversationId, emit, onActivity, viewerId],
  );

  const sendFile = useCallback(
    async (outgoing: OutgoingFile, storageKey: string) => {
      const id = newId();
      // Only a recording — which carries duration and peaks — is a voice
      // message. Everything else is a file.
      const messageType =
        outgoing.kind === "image" ? "image" : outgoing.voice ? "voice" : "file";

      // No optimistic bubble for files: the upload has already finished by the
      // time this runs, so the wait is over and a placeholder would flash.
      const ack = await emit("message:send", {
        id,
        conversation_id: conversationId,
        type: messageType,
        attachments: [
          {
            storage_key: storageKey,
            original_filename: outgoing.filename ?? null,
          },
        ],
        voice: outgoing.voice
          ? {
              duration_ms: outgoing.voice.durationMs,
              waveform_peaks: outgoing.voice.peaks,
            }
          : null,
      });

      if (ack.ok && ack.data) {
        setMessages((current) =>
          mergeMessages(current, [
            { ...(ack.data as PendingMessage), pending: false },
          ]),
        );
        onActivity();
        return;
      }

      // Same id down the HTTP path, so a retry cannot post the file twice.
      const { data, error: failure } = await api.POST(
        "/v1/conversations/{conversation_id}/messages",
        {
          params: { path: { conversation_id: conversationId } },
          body: {
            id,
            type: messageType,
            attachments: [
              {
                storage_key: storageKey,
                original_filename: outgoing.filename ?? null,
              },
            ],
            voice: outgoing.voice
              ? {
                  duration_ms: outgoing.voice.durationMs,
                  waveform_peaks: outgoing.voice.peaks,
                }
              : null,
          },
        },
      );

      if (failure || !data) {
        throw new Error(
          errorMessage(failure, ack.message ?? "That file did not send."),
        );
      }
      setMessages((current) =>
        mergeMessages(current, [{ ...data, pending: false }]),
      );
      onActivity();
    },
    [conversationId, emit, onActivity],
  );

  function handleDraftChange(value: string) {
    const now = Date.now();
    // Throttled: one ping per idle window, not one per keystroke.
    if (value && now - typingSentAt.current > TYPING_IDLE_MS) {
      typingSentAt.current = now;
      void emit("typing:ping", { conversation_id: conversationId });
    }
  }

  const typingNames = Object.keys(typingUsers)
    .map((id) => members[id]?.display_name)
    .filter(Boolean) as string[];

  return (
    <section className="flex min-h-0 flex-1 flex-col bg-ground">
      <ThreadHeader
        conversation={conversation}
        typingNames={typingNames}
        onOpenGroup={onOpenGroup}
      />

      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-6 sm:px-8">
        <div className="mx-auto flex max-w-[46rem] flex-col gap-1">
          {loading && <ThreadSkeleton />}
          {!loading && messages.length === 0 && (
            <EmptyThread name={conversation.title} />
          )}

          {messages.map((message, index) => {
            const previous = messages[index - 1];
            const showDay =
              !previous ||
              formatDayLabel(previous.created_at) !==
                formatDayLabel(message.created_at);
            if (message.type === "system") {
              const text = renderSystemMessage(
                message,
                (id) => members[id ?? ""]?.display_name ?? "Someone",
                language,
              );
              return (
                <div key={message.id} className="flex flex-col">
                  {showDay && (
                    <DayDivider label={formatDayLabel(message.created_at)} />
                  )}
                  {text && (
                    <p className="py-1.5 text-center text-[12.5px] text-ink-soft">
                      {text}
                    </p>
                  )}
                </div>
              );
            }

            const mine = message.sender_id === viewerId;
            const seenBy =
              mine && !message.pending
                ? readBy(conversation.members, viewerId, message.seq)
                : [];

            return (
              <div key={message.id} className="flex flex-col">
                {showDay && (
                  <DayDivider label={formatDayLabel(message.created_at)} />
                )}
                <Bubble
                  message={message}
                  mine={mine}
                  senderName={members[message.sender_id ?? ""]?.display_name}
                  seenCount={seenBy.length}
                  onRetry={() => void send(message.body ?? "", message.id)}
                  translation={translations[message.id] ?? null}
                  onTranslated={(text) =>
                    setTranslations((current) => ({
                      ...current,
                      [message.id]: text,
                    }))
                  }
                  onClearTranslation={() =>
                    setTranslations((current) => {
                      const { [message.id]: _removed, ...rest } = current;
                      return rest;
                    })
                  }
                />
              </div>
            );
          })}
          <div ref={bottom} />
        </div>
      </div>

      <Composer
        conversationId={conversationId}
        placeholder={`Message ${conversation.title ?? ""}`}
        onSendText={(body) => send(body)}
        onSendFile={sendFile}
        onTyping={handleDraftChange}
      />
    </section>
  );
}

function DayDivider({ label }: { label: string }) {
  return (
    <div className="my-4 flex items-center gap-3">
      <span className="h-px flex-1 bg-rule-soft" />
      <span className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-soft">
        {label}
      </span>
      <span className="h-px flex-1 bg-rule-soft" />
    </div>
  );
}

function ThreadHeader({
  conversation,
  typingNames,
  onOpenGroup,
}: {
  conversation: ConversationSummary;
  typingNames: string[];
  onOpenGroup?: () => void;
}) {
  const t = useT();
  return (
    <header className="flex items-center gap-3 border-b border-rule bg-surface px-4 py-3 sm:px-8">
      <Avatar name={conversation.title ?? "?"} url={conversation.avatar_url} />
      <div className="flex min-w-0 flex-1 flex-col">
        <span className="truncate font-semibold tracking-tight text-ink">
          {conversation.title}
        </span>
        <span className="h-4 text-[12.5px] text-ink-soft" aria-live="polite">
          {typingNames.length > 0 && (
            <span className="flex items-center gap-1.5 text-accent-ink">
              <TypingDots />
              {typingNames.length === 1
                ? `${typingNames[0]} is typing`
                : `${typingNames.length} people are typing`}
            </span>
          )}
          {typingNames.length === 0 && conversation.type === "group" && (
            <span>
              {t("chat.memberCount", { count: conversation.members.length })}
            </span>
          )}
        </span>
      </div>
      <AssistSwitch conversation={conversation} />
      {conversation.type === "group" && onOpenGroup && (
        <button
          type="button"
          onClick={onOpenGroup}
          className="shrink-0 rounded-lg border border-rule px-2.5 py-1.5 text-[12.5px] font-medium text-ink-mid transition-colors hover:border-accent hover:text-ink"
        >
          {t("chat.members")}
        </button>
      )}
    </header>
  );
}

function TypingDots() {
  return (
    <span aria-hidden className="flex items-center gap-[3px]">
      {[0, 1, 2].map((i) => (
        <span
          key={i}
          className="tt-dot size-1.5 rounded-full bg-current"
          style={{ animationDelay: `${i * 160}ms` }}
        />
      ))}
    </span>
  );
}

function Bubble({
  message,
  mine,
  senderName,
  seenCount,
  onRetry,
  translation,
  onTranslated,
  onClearTranslation,
}: {
  message: PendingMessage;
  mine: boolean;
  senderName?: string;
  seenCount: number;
  onRetry: () => void;
  translation: string | null;
  onTranslated: (text: string) => void;
  onClearTranslation: () => void;
}) {
  const t = useT();
  // Whether this reader has asked to see the words as they were written.
  // Per-bubble and not remembered: "show me the original of this one" is a
  // glance, not a setting.
  const [original, setOriginal] = useState(false);
  // What the person actually said. A spoken message is stored canonically in
  // English, so for those `body` is itself a rendering and the real sentence
  // is `original_body`; a typed message has no such distinction.
  const spoken = message.original_body ?? message.body ?? '';
  if (message.deleted_at) {
    return (
      <div className={`flex ${mine ? "justify-end" : "justify-start"} py-0.5`}>
        <span className="rounded-bubble border border-dashed border-rule px-3.5 py-2 text-[14px] italic text-ink-soft">
          {t("chat.deleted")}
        </span>
      </div>
    );
  }

  return (
    <div className={`flex ${mine ? "justify-end" : "justify-start"} py-0.5`}>
      <div
        className={[
          "tt-bubble group max-w-[min(34rem,78%)] rounded-bubble px-3.5 py-2 text-[15px] leading-relaxed",
          mine
            ? "bg-bubble-self text-ink"
            : "border border-rule bg-bubble-other text-ink",
          message.failed ? "border border-danger" : "",
        ].join(" ")}
      >
        {!mine && senderName && (
          <p className="mb-0.5 text-[12.5px] font-semibold text-accent-ink">
            {senderName}
          </p>
        )}
        {message.attachments?.map((attachment) => (
          <div key={attachment.id} className="mb-1.5">
            <AttachmentView
              attachment={attachment}
              voice={message.voice}
              mine={mine}
            />
          </div>
        ))}
        {message.body && (
          <p className="whitespace-pre-wrap break-words">
            {original ? spoken : (translation ?? message.translated_body ?? message.body)}
          </p>
        )}
        {/* The words as they were written, one click away. Shown only when
            there is a difference to show — a rendering identical to the
            original makes this a control that appears to do nothing. */}
        {!mine &&
          !message.deleted_at &&
          (translation ?? message.translated_body ?? message.body) !== spoken && (
            <button
              type="button"
              onClick={() => setOriginal((value) => !value)}
              className="self-start text-xs text-[var(--ink-soft)] underline-offset-2 hover:underline"
            >
              {original ? t("message.showTranslation") : t("message.showOriginal")}
            </button>
          )}
        {/* Offered on other people's messages only: translating your own
            words back to yourself is not a thing anyone needs. */}
        {!mine &&
          !message.pending &&
          (message.body || message.voice?.transcript) && (
            <MessageLanguageActions
              messageId={message.id}
              translation={translation}
              onTranslated={(text) => onTranslated(text)}
              onClear={onClearTranslation}
            />
          )}
        {/* Yours, sent, and a text message.
            `type === "text"` mirrors `MessageService.edit`, which refuses
            anything else outright: an image with a caption has a body, so
            without this it would offer Edit and then come back "Only text
            messages can be edited" after the person had already chosen it.
            A pending bubble has no server-side id to edit at all. */}
        {mine &&
          message.type === "text" &&
          !message.pending &&
          !message.failed &&
          message.body && (
            <MessageActions messageId={message.id} body={message.body} />
          )}
        {/* What Tok-Tok noticed, on the message that caused it.
            Visible to both people on purpose: a promise tracked on one
            person's screen and invisible on the other's is the
            surveillance version of this feature. */}
        {message.assist && (
          <p className="mt-1.5 flex items-center gap-1.5 border-t border-rule-soft pt-1.5 text-[11px] text-ink-soft">
            <span aria-hidden className="text-accent">
              {message.assist.kind === "promise" ? "◷" : "↩"}
            </span>
            <span>
              {message.assist.kind === "promise"
                ? `Tracking this promise about ${message.assist.summary}`
                : `Waiting on a reply about ${message.assist.summary}`}
            </span>
          </p>
        )}
        <p className="mt-1 flex items-center justify-end gap-1.5 text-[11px] text-ink-soft">
          {/* Beside the timestamp rather than above the text: it describes
              the message, it is not part of it, and a label that pushes the
              words down changes how the thread reads. */}
          <CategoryLabel category={message.category} />
          {message.edited_at && <span>edited</span>}
          <span>{formatTime(message.created_at)}</span>
          {mine && (
            <Status message={message} seenCount={seenCount} onRetry={onRetry} />
          )}
        </p>
      </div>
    </div>
  );
}

function Status({
  message,
  seenCount,
  onRetry,
}: {
  message: PendingMessage;
  seenCount: number;
  onRetry: () => void;
}) {
  if (message.failed) {
    return (
      <button
        type="button"
        onClick={onRetry}
        className="font-semibold text-danger underline-offset-2 hover:underline"
      >
        Retry
      </button>
    );
  }
  if (message.pending) return <span aria-label="Sending">·</span>;
  // Ticks: one for delivered to the server, two once someone has read it.
  return (
    <span
      aria-label={seenCount > 0 ? "Read" : "Sent"}
      className={seenCount > 0 ? "text-accent-ink" : ""}
    >
      {seenCount > 0 ? "✓✓" : "✓"}
    </span>
  );
}

function Avatar({ name, url }: { name: string; url?: string | null }) {
  if (url) {
    // eslint-disable-next-line @next/next/no-img-element
    return (
      <img
        src={url}
        alt=""
        className="size-9 shrink-0 rounded-full object-cover"
      />
    );
  }
  return (
    <span
      aria-hidden
      className="flex size-9 shrink-0 items-center justify-center rounded-full bg-accent-wash text-sm font-semibold text-accent-ink"
    >
      {name.trim().charAt(0).toUpperCase() || "?"}
    </span>
  );
}

function EmptyThread({ name }: { name: string | null }) {
  const t = useT();
  return (
    <div className="flex flex-col items-center gap-2 py-16 text-center">
      <p className="text-[17px] font-semibold text-ink">
        {t("chat.noMessages")}
      </p>
      <p className="max-w-[32ch] text-[14.5px] text-ink-soft">
        Say hello to {name ?? "them"}. Everything you send here is delivered
        instantly.
      </p>
    </div>
  );
}

function ThreadSkeleton() {
  return (
    <div aria-busy="true" className="flex flex-col gap-3 py-4">
      {[70, 45, 60, 35].map((width, i) => (
        <div
          key={i}
          className={`h-9 animate-pulse rounded-bubble bg-surface-raised ${i % 2 ? "self-end" : "self-start"}`}
          style={{ width: `${width}%` }}
        />
      ))}
    </div>
  );
}

/**
 * Whether Tok-Tok reads this conversation for commitments.
 *
 * In the header rather than behind a settings page: it decides what happens
 * to these messages, and a setting that does that should be visible from
 * the conversation it applies to.
 *
 * Optimistic, because the server's answer only confirms what was asked for
 * and a switch that waits a round trip to move reads as a click that did
 * not register. The response is still applied — it is authoritative for the
 * case where the stored value resolves to something other than expected.
 */
function AssistSwitch({ conversation }: { conversation: ConversationSummary }) {
  const [on, setOn] = useState(Boolean(conversation.assist_enabled));

  // Re-seeded when the conversation changes: the component is reused
  // across threads and would otherwise show the previous one's state.
  useEffect(() => {
    setOn(Boolean(conversation.assist_enabled));
  }, [conversation.id, conversation.assist_enabled]);

  const toggle = useCallback(async () => {
    const next = !on;
    setOn(next);
    try {
      const { data } = await api.PUT(
        "/v1/conversations/{conversation_id}/assist",
        {
          params: { path: { conversation_id: conversation.id } },
          body: { enabled: next },
        },
      );
      setOn(data ? Boolean(data.assist_enabled) : !next);
    } catch {
      setOn(!next);
    }
  }, [conversation.id, on]);

  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      onClick={() => void toggle()}
      title={
        on
          ? "Tok-Tok is reading this chat for reminders"
          : "Tok-Tok is not reading this chat"
      }
      className={[
        "shrink-0 rounded-full border px-3 py-1.5 text-[11px] font-semibold transition-colors",
        on
          ? "border-accent bg-accent-wash text-accent"
          : "border-rule text-ink-soft hover:text-ink-mid",
      ].join(" ")}
    >
      {on ? "Assist on" : "Assist off"}
    </button>
  );
}
