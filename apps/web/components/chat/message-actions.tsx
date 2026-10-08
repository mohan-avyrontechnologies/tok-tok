"use client";

/**
 * Correcting or withdrawing something you sent.
 *
 * `PATCH` and `DELETE /v1/messages/{id}` have existed since the chat surface
 * was built and no client has ever called them — the server could edit and
 * soft-delete, and the only way to reach either was by hand. This is the half
 * that was missing, on the client that had `edited` in its bubble already and
 * no way to produce it.
 *
 * ## Why nothing here holds the result
 *
 * Both calls make the server broadcast `message:updated`, which `thread.tsx`
 * already merges. So this does not update any list, does not lift state, and
 * does not need the thread to pass a setter down: it calls, and the message
 * changes underneath it the same way it would if the edit had come from the
 * person's phone. One path for both, rather than an optimistic update here and
 * a socket update there that have to agree.
 *
 * ## Why delete confirms inline rather than in a dialog
 *
 * A soft delete is reversible in the database and irreversible to the reader —
 * the other person may already have seen it, and the bubble becomes "This
 * message was deleted" for everybody. That deserves a second tap and does not
 * deserve a modal: a dialog for this would be the heaviest thing on the screen
 * for the smallest decision on it. The button becomes its own confirmation and
 * reverts if you look away.
 */

import { useEffect, useRef, useState } from "react";

import { api, errorMessage } from "@/lib/api";

/** How long "Delete?" waits before deciding you meant to click elsewhere. */
const CONFIRM_MS = 4000;

export function MessageActions({
  messageId,
  body,
}: {
  messageId: string;
  body: string;
}) {
  const [mode, setMode] = useState<"idle" | "editing" | "confirming">("idle");
  const [draft, setDraft] = useState(body);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  // The confirmation is a state, so it needs to stop being one. Without this a
  // "Delete?" left on screen from ten minutes ago is a single stray click away
  // from removing a message nobody was looking at.
  useEffect(() => {
    if (mode !== "confirming") return;
    const timer = setTimeout(() => setMode("idle"), CONFIRM_MS);
    return () => clearTimeout(timer);
  }, [mode]);

  useEffect(() => {
    if (mode === "editing") input.current?.focus();
  }, [mode]);

  async function save() {
    const next = draft.trim();
    if (!next) {
      // An empty edit is a delete wearing the wrong hat, and the server would
      // refuse it anyway (`min_length=1`). Saying so beats a 422.
      setError("An empty message is a deletion. Use Delete instead.");
      return;
    }
    // Trimmed on both sides, matching `isNoOpEdit` on Android: adding and then
    // removing a trailing space is not an edit, and letting it through would
    // stamp `edited_at` and put "edited" on a message nobody edited.
    if (next === body.trim()) {
      setMode("idle");
      return;
    }
    setBusy(true);
    setError(null);
    const result = await api.PATCH("/v1/messages/{message_id}", {
      params: { path: { message_id: messageId } },
      body: { body: next },
    });
    setBusy(false);
    if (result.error) {
      setError(errorMessage(result.error, "Could not save that edit."));
      return;
    }
    // No local update: `message:updated` is already on its way.
    setMode("idle");
  }

  async function remove() {
    setBusy(true);
    setError(null);
    const result = await api.DELETE("/v1/messages/{message_id}", {
      params: { path: { message_id: messageId } },
    });
    setBusy(false);
    if (result.error) {
      setError(errorMessage(result.error, "Could not delete that."));
      setMode("idle");
      return;
    }
    // The bubble becomes "This message was deleted" when the broadcast lands.
  }

  if (mode === "editing") {
    return (
      <div className="mt-1.5 flex flex-col gap-1.5">
        <textarea
          ref={input}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            // Enter saves, Shift+Enter is a newline — the same contract the
            // composer has, because this is the same act in a different place.
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              void save();
            }
            if (event.key === "Escape") {
              setDraft(body);
              setMode("idle");
            }
          }}
          rows={Math.min(6, draft.split("\n").length + 1)}
          className="w-full resize-none rounded-lg border border-rule bg-surface px-2.5 py-1.5 text-[14px] text-ink"
          aria-label="Edit message"
        />
        <div className="flex items-center gap-3 text-[11px]">
          <button
            type="button"
            onClick={() => void save()}
            disabled={busy}
            className="font-semibold text-accent-ink disabled:opacity-50"
          >
            {busy ? "Saving" : "Save"}
          </button>
          <button
            type="button"
            onClick={() => {
              setDraft(body);
              setMode("idle");
              setError(null);
            }}
            className="text-ink-soft"
          >
            Cancel
          </button>
          {error && <span className="text-danger">{error}</span>}
        </div>
      </div>
    );
  }

  return (
    <div className="mt-1 flex items-center gap-3 text-[11px]">
      {/* Shown on hover on a pointer device and always on touch, where there
          is no hover to reveal anything. `group-hover` with `opacity` rather
          than `hidden`, so the bubble does not change height when the pointer
          crosses it. */}
      <button
        type="button"
        onClick={() => {
          setDraft(body);
          setMode("editing");
        }}
        className="text-ink-soft opacity-0 transition-opacity group-hover:opacity-100 focus-visible:opacity-100 max-md:opacity-100"
      >
        Edit
      </button>
      <button
        type="button"
        onClick={() =>
          mode === "confirming" ? void remove() : setMode("confirming")
        }
        disabled={busy}
        className={[
          "transition-opacity focus-visible:opacity-100 max-md:opacity-100 disabled:opacity-50",
          mode === "confirming"
            ? "font-semibold text-danger opacity-100"
            : "text-ink-soft opacity-0 group-hover:opacity-100",
        ].join(" ")}
      >
        {busy
          ? "Deleting"
          : mode === "confirming"
            ? "Really delete?"
            : "Delete"}
      </button>
      {error && <span className="text-danger">{error}</span>}
    </div>
  );
}
