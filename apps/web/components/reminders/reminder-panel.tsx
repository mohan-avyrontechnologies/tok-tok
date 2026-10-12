"use client";

/**
 * Reminders, on the web.
 *
 * One dialog doing two jobs, because they are the same job from the user's
 * side: say what you want, and see what you already asked for. Typing and
 * speaking land in exactly the same place — the spoken path posts to
 * `/v1/ai/transcribe` (the pipeline voice routing already uses) and sends the
 * English that comes back to `/v1/reminders/parse`. There is no second
 * understanding path here and no reminder logic in the browser.
 *
 * English only on screen, deliberately, and for the same reason the routing
 * panel is: the title on the confirmation card is the text that will be
 * saved, so localising the chrome around it would make the one screen that
 * must be unambiguous read as half translated.
 *
 * Nothing is created until `Set Reminder` is pressed. `/parse` writes
 * nothing at all, which is what makes the card a genuine confirmation rather
 * than a receipt for something that already happened.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import type { components } from "@toktok/api-client";

import { Button } from "@/components/ui/button";
import { SAVE_TIMEOUT_MS, timedOut, timeoutSignal } from "@toktok/contracts";

import { api, errorMessage } from "@/lib/api";
import { useEnglishT } from "@/lib/i18n";
import { ObligationList } from "@/components/obligations/obligation-list";
import { CATEGORIES, select, type Category } from "@/lib/note-categories";
import { useObligationsUi } from "@/lib/use-obligations-ui";
import { RecorderError, VoiceRecorder, formatDuration } from "@/lib/recorder";

type Reminder = components["schemas"]["ReminderOut"];
type Preview = components["schemas"]["ReminderPreview"];

type Stage =
  | "idle"
  | "recording"
  | "transcribing"
  | "parsing"
  | "confirming"
  | "choosing"
  | "saving";

/** The zone the browser is actually in, which the server must not guess. */
function browserZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Kolkata";
  } catch {
    return "Asia/Kolkata";
  }
}

export function ReminderPanel({ onClose }: { onClose: () => void }) {
  const t = useEnglishT();

  const [stage, setStage] = useState<Stage>("idle");
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [question, setQuestion] = useState<string | null>(null);

  const [preview, setPreview] = useState<Preview | null>(null);
  // The title is editable on the card: a misheard word should be fixable
  // before it becomes a reminder rather than after.
  const [title, setTitle] = useState("");

  const [all, setAll] = useState<Reminder[]>([]);
  const [category, setCategory] = useState<Category>('today');
  const [overdue, setOverdue] = useState<Reminder[]>([]);
  const [today, setToday] = useState<Reminder[]>([]);
  const [upcoming, setUpcoming] = useState<Reminder[]>([]);
  const [loading, setLoading] = useState(true);

  // Which list to draw. Null until the answer arrives, so the seven
  // categories are not rendered for a frame and then replaced.
  const fourViews = useObligationsUi();
  // Bumped after anything is saved here, so the obligation list refetches.
  // The create flow still writes reminders, and one of the four views shows
  // them, so saving has to reach a list this component does not own.
  const [version, setVersion] = useState(0);

  const [level, setLevel] = useState(0);
  const [elapsed, setElapsed] = useState(0);
  const recorder = useRef<VoiceRecorder | null>(null);
  const ticker = useRef<ReturnType<typeof setInterval> | null>(null);

  const zone = browserZone();

  // --- the list ------------------------------------------------------------
  const buckets = { today, overdue, upcoming, all };
  const current = CATEGORIES.find((option) => option.key === category) ?? CATEGORIES[0];

  const refresh = useCallback(async () => {
    // Tell the obligation list to run its own fetch again. The create flow
    // above still writes reminders, and one of the four views shows them, so
    // a save has to reach a list this component does not own.
    setVersion((n) => n + 1);
    if (fourViews) {
      // The seven categories are not on screen, so their data is not worth
      // a request on every action.
      setLoading(false);
      return;
    }
    const { data, error: failed } = await api.GET("/v1/reminders", {
      // `include_done` so Completed is a filter over what is already
      // here rather than a second request on every tab change. The
      // archive is small — these are one person's own reminders.
      params: { query: { timezone: zone, include_done: true } },
    });
    if (failed) {
      setError(t("reminders.errorLoad"));
      setLoading(false);
      return;
    }
    setOverdue((data?.overdue ?? []) as Reminder[]);
    setToday((data?.today ?? []) as Reminder[]);
    setUpcoming((data?.upcoming ?? []) as Reminder[]);
    // Everything, finished included. The three buckets above are
    // live-only and decided by the server, because "today" depends on
    // a timezone; the other four categories are derived from this.
    setAll((data?.reminders ?? []) as Reminder[]);
    setLoading(false);
  }, [zone, t, fourViews]);

  useEffect(() => {
    // Still waiting on the flag. Fetching now would mean a request for a
    // list that may never be shown.
    if (fourViews === null) return;
    if (fourViews) {
      setLoading(false);
      return;
    }
    void refresh();
  }, [fourViews, refresh]);

  // The microphone must be released however this unmounts — a dialog closed
  // mid-recording otherwise leaves the browser's recording indicator lit.
  useEffect(
    () => () => {
      if (ticker.current) clearInterval(ticker.current);
      recorder.current?.cancel();
    },
    [],
  );

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  // --- speaking ------------------------------------------------------------
  async function startRecording() {
    setError(null);
    setQuestion(null);
    const instance = new VoiceRecorder();
    recorder.current = instance;
    try {
      await instance.start((value) => setLevel(value));
    } catch (failed) {
      setError(
        failed instanceof RecorderError
          ? failed.message
          : t("reminders.errorParse"),
      );
      return;
    }
    setStage("recording");
    setElapsed(0);
    const startedAt = Date.now();
    ticker.current = setInterval(() => setElapsed(Date.now() - startedAt), 100);
  }

  function cancelRecording() {
    if (ticker.current) clearInterval(ticker.current);
    recorder.current?.cancel();
    recorder.current = null;
    setLevel(0);
    setStage("idle");
  }

  async function finishRecording() {
    if (ticker.current) clearInterval(ticker.current);
    const instance = recorder.current;
    if (!instance) return;
    setStage("transcribing");
    setLevel(0);

    let recording: Awaited<ReturnType<VoiceRecorder["stop"]>>;
    try {
      recording = await instance.stop();
    } catch {
      setStage("idle");
      setError(t("reminders.errorParse"));
      return;
    }
    recorder.current = null;

    const form = new FormData();
    form.append("audio", recording.blob, "utterance.webm");

    // The same endpoint voice routing uses, unchanged. What comes back is
    // English whatever was spoken, so there is nothing here to strip.
    const heard = await api.POST("/v1/ai/transcribe", {
      body: {} as never,
      bodySerializer: () => form,
    });

    if (heard.error || !heard.data) {
      setStage("idle");
      setError(errorMessage(heard.error, t("reminders.errorParse")));
      return;
    }
    if (heard.data.stub) {
      setStage("idle");
      setError(
        "Speech recognition is not set up, so this cannot be set by voice.",
      );
      return;
    }

    const english = heard.data.text.trim();
    if (!english) {
      setStage("idle");
      setError(t("voice.errorHeardNothing"));
      return;
    }

    setText(english);
    await understand(english, heard.data.language);
  }

  // --- understanding -------------------------------------------------------
  const understand = useCallback(
    async (phrase: string, language?: string | null) => {
      const said = phrase.trim();
      if (!said) return;

      setStage("parsing");
      setError(null);
      setQuestion(null);

      const { data, error: failed } = await api.POST("/v1/reminders/parse", {
        body: {
          text: said,
          timezone: zone,
          language: language ?? null,
          source: language ? "voice" : "text",
        },
      });

      if (failed || !data) {
        setStage("idle");
        setError(errorMessage(failed, t("reminders.errorParse")));
        return;
      }

      const result = data as Preview;
      setPreview(result);
      setTitle(result.title);

      if (result.needs_clarification) {
        // Not an error — a question. The text stays in the box so the user
        // adds the missing half rather than starting again.
        setStage("idle");
        setQuestion(result.question);
        return;
      }

      if (result.action === "list_today" || result.action === "list_upcoming") {
        setStage("idle");
        setText("");
        await refresh();
        return;
      }

      if (result.action === "unknown") {
        setStage("idle");
        setQuestion(t("reminders.errorParse"));
        return;
      }

      if (result.action === "create") {
        setStage("confirming");
        return;
      }

      // Everything else acts on a reminder that already exists.
      if (result.matches.length === 0) {
        setStage("idle");
        setQuestion(t("reminders.nothingMatched"));
        return;
      }
      if (result.matches.length > 1) {
        // Refused on purpose. Picking the closest would silently change one
        // of several reminders the phrase could have meant.
        setStage("choosing");
        return;
      }
      await applyTo(result, result.matches[0]!.id);
    },
    [zone, t, refresh],
  );

  // --- acting --------------------------------------------------------------
  const applyTo = useCallback(
    async (result: Preview, reminderId: string) => {
      setStage("saving");
      setError(null);

      const target = { params: { path: { reminder_id: reminderId } } };
      let failed: unknown = null;

      if (result.action === "cancel") {
        ({ error: failed } = await api.DELETE(
          "/v1/reminders/{reminder_id}",
          target,
        ));
      } else if (result.action === "complete") {
        ({ error: failed } = await api.POST(
          "/v1/reminders/{reminder_id}/complete",
          target,
        ));
      } else if (result.action === "pause") {
        ({ error: failed } = await api.POST(
          "/v1/reminders/{reminder_id}/pause",
          target,
        ));
      } else if (result.action === "resume") {
        ({ error: failed } = await api.POST(
          "/v1/reminders/{reminder_id}/resume",
          target,
        ));
      } else if (result.action === "snooze") {
        ({ error: failed } = await api.POST(
          "/v1/reminders/{reminder_id}/snooze",
          {
            ...target,
            // The parser's duration when it heard one; ten minutes is the
            // conventional default for a bare "snooze this".
            body: { minutes: result.snooze_minutes ?? 10 },
          },
        ));
      } else if (result.action === "reschedule" && result.due_at) {
        ({ error: failed } = await api.PATCH("/v1/reminders/{reminder_id}", {
          ...target,
          // Explicitly false: moving a repeating reminder to a new time
          // keeps the repeat. Dropping the rule is a separate request that
          // the user has to actually make.
          body: {
            due_at: result.due_at,
            timezone: zone,
            clear_recurrence: false,
          },
        }));
      }

      if (failed) {
        setStage("idle");
        setError(errorMessage(failed, t("reminders.errorSave")));
        return;
      }

      setStage("idle");
      setText("");
      setPreview(null);
      await refresh();
    },
    [zone, t, refresh],
  );

  async function create() {
    if (!preview?.due_at) return;
    const cleaned = title.trim();
    if (!cleaned) return;

    setStage("saving");
    setError(null);

    // Bounded, where nothing in this app was before. A reminder created
    // against a sleeping instance used to hang with the panel stuck on
    // "saving" and no error anywhere — which is how one set for 6pm never
    // rang and nothing said why. Ninety seconds outlasts the 72-second
    // cold start that was measured, so a slow server still succeeds.
    const deadline = timeoutSignal(SAVE_TIMEOUT_MS);
    let failed: unknown = null;
    try {
      ({ error: failed } = await api.POST("/v1/reminders", {
        signal: deadline.signal,
        body: {
        title: cleaned,
        due_at: preview.due_at,
        timezone: preview.timezone,
        // Everything this panel creates is somebody reminding themselves of
        // something. The other seven types are set by the engine that
        // derives them from messages, which does not exist yet.
        type: "personal",
        recurrence: preview.recurrence
          ? {
              freq: preview.recurrence.freq,
              interval: preview.recurrence.interval,
              by_weekday: preview.recurrence.by_weekday,
              by_monthday: preview.recurrence.by_monthday,
              hour: preview.recurrence.hour,
              minute: preview.recurrence.minute,
            }
          : null,
          source: "text",
          source_transcript: text || null,
        },
      }));
    } catch (thrown) {
      // A browser has no alarm to fall back on — the phone keeps a local
      // one, a tab cannot — so the only thing that helps here is saying
      // plainly that nobody knows whether it saved. Claiming it failed
      // would be a guess, and acting on that guess means setting the same
      // reminder twice.
      setStage("confirming");
      setError(
        timedOut(thrown) ? t("reminders.errorSlow") : t("reminders.errorSave"),
      );
      return;
    } finally {
      deadline.cancel();
    }

    if (failed) {
      setStage("confirming");
      setError(errorMessage(failed, t("reminders.errorSave")));
      return;
    }

    setStage("idle");
    setPreview(null);
    setText("");
    await refresh();
  }

  async function act(
    reminderId: string,
    action: "complete" | "snooze" | "cancel" | "pause" | "resume",
  ) {
    setError(null);
    const target = { params: { path: { reminder_id: reminderId } } };

    if (action === "cancel") {
      await api.DELETE("/v1/reminders/{reminder_id}", target);
    } else if (action === "complete") {
      await api.POST("/v1/reminders/{reminder_id}/complete", target);
    } else if (action === "pause") {
      await api.POST("/v1/reminders/{reminder_id}/pause", target);
    } else if (action === "resume") {
      await api.POST("/v1/reminders/{reminder_id}/resume", target);
    } else {
      await api.POST("/v1/reminders/{reminder_id}/snooze", {
        ...target,
        body: { minutes: 10 },
      });
    }
    await refresh();
  }

  const busy =
    stage === "transcribing" || stage === "parsing" || stage === "saving";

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
        aria-label={t("reminders.title")}
        className="tt-rise flex max-h-[85vh] w-full max-w-[32rem] flex-col gap-4 overflow-y-auto rounded-xl border border-rule bg-surface p-6 shadow-lg"
      >
        <div className="flex items-center justify-between">
          <h2 className="text-[18px] font-bold tracking-tight text-ink">
            {t("reminders.title")}
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="text-[13px] text-ink-soft transition-colors hover:text-ink"
          >
            {t("voice.close")}
          </button>
        </div>

        {/* --- asking --- */}
        {stage === "recording" ? (
          <RecordingStage
            level={level}
            elapsed={elapsed}
            onCancel={cancelRecording}
            onFinish={() => void finishRecording()}
          />
        ) : busy ? (
          <Working
            label={
              stage === "transcribing"
                ? t("reminders.hearing")
                : stage === "saving"
                  ? t("reminders.saving")
                  : t("reminders.understanding")
            }
          />
        ) : stage === "confirming" && preview ? (
          <ConfirmCard
            preview={preview}
            title={title}
            onTitle={setTitle}
            onCancel={() => {
              setPreview(null);
              setStage("idle");
            }}
            onConfirm={() => void create()}
          />
        ) : stage === "choosing" && preview ? (
          <ChooseOne
            preview={preview}
            onPick={(id) => void applyTo(preview, id)}
            onCancel={() => {
              setPreview(null);
              setStage("idle");
            }}
          />
        ) : (
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void understand(text);
            }}
            className="flex flex-col gap-2"
          >
            <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
              {t("reminders.inputLabel")}
              <textarea
                value={text}
                onChange={(event) => setText(event.target.value)}
                rows={2}
                autoFocus
                placeholder={t("reminders.placeholder")}
                className="resize-none rounded-lg border border-rule bg-ground px-3 py-2 text-[14px] font-normal text-ink transition-colors placeholder:text-ink-soft/70 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
              />
            </label>
            <div className="flex items-center gap-2">
              <Button type="submit" disabled={!text.trim()}>
                {t("reminders.understand")}
              </Button>
              <button
                type="button"
                onClick={() => void startRecording()}
                className="flex items-center gap-1.5 rounded-full border border-rule px-3 py-1.5 text-[13px] text-ink-mid transition-colors hover:border-accent hover:text-ink"
              >
                <MicIcon className="size-3.5" />
                {t("reminders.speak")}
              </button>
            </div>
          </form>
        )}

        {question && (
          <p className="rounded-lg border border-accent/30 bg-accent/5 px-3 py-2 text-[13px] text-ink">
            {question}
          </p>
        )}
        {error && (
          <p role="alert" className="text-[13px] text-danger">
            {error}
          </p>
        )}

        {/* --- what is already set --- */}
        {stage !== "confirming" && stage !== "choosing" && fourViews && (
          <ObligationList version={version} onError={setError} />
        )}
        {stage !== "confirming" && stage !== "choosing" && fourViews === false && (
          <div className="flex flex-col gap-4 border-t border-rule pt-4">
            {/* Seven, so they scroll rather than wrap onto a second row
                that would push the list down the page. The selected chip
                is the heading — the section below carries its name. */}
            <div className="-mx-1 flex gap-2 overflow-x-auto px-1 pb-1">
              {CATEGORIES.map((option) => {
                const selected = option.key === category;
                const count = select(option.key, buckets).length;
                return (
                  <button
                    key={option.key}
                    type="button"
                    onClick={() => setCategory(option.key)}
                    aria-pressed={selected}
                    className={[
                      "flex shrink-0 items-center gap-2 rounded-full border px-3 py-1.5 text-xs transition-colors",
                      selected
                        ? "border-accent bg-accent-wash font-medium text-accent"
                        : "border-rule text-ink-soft hover:text-ink-mid",
                    ].join(" ")}
                  >
                    {option.label}
                    {/* Only when there is something to count. A row of
                        zeroes is noise, and the one number that matters —
                        three things overdue — is lost in it. */}
                    {count > 0 && <span className="font-semibold">{count}</span>}
                  </button>
                );
              })}
            </div>

            <Section
              heading={current.label}
              empty={current.empty}
              reminders={select(category, buckets)}
              loading={loading}
              onAct={(id, action) => void act(id, action)}
            />
          </div>
        )}
      </div>
    </div>
  );
}

/**
 * The confirmation card.
 *
 * Title and time, and two buttons. This is the screen the whole feature rests
 * on: what it says is exactly what gets saved, which is why the title is an
 * input rather than a label.
 */
function ConfirmCard({
  preview,
  title,
  onTitle,
  onCancel,
  onConfirm,
}: {
  preview: Preview;
  title: string;
  onTitle: (value: string) => void;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const t = useEnglishT();
  return (
    <div className="flex flex-col gap-3 rounded-xl border border-rule bg-ground p-4">
      <span className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-soft">
        {t("reminders.heading")}
      </span>

      <input
        value={title}
        onChange={(event) => onTitle(event.target.value)}
        aria-label={t("reminders.inputLabel")}
        className="rounded-lg border border-transparent bg-transparent text-[17px] font-semibold text-ink transition-colors focus:border-accent focus:bg-surface focus:px-2 focus:py-1 focus:outline-none"
      />

      <p className="text-[14px] text-ink-mid">{preview.due_label}</p>
      {preview.recurrence && (
        <p className="text-[13px] text-ink-soft">
          {t("reminders.repeats")} · {preview.recurrence.label}
        </p>
      )}

      <div className="mt-1 flex items-center gap-2">
        <button
          type="button"
          onClick={onCancel}
          className="rounded-full border border-rule px-4 py-1.5 text-[13px] text-ink-mid transition-colors hover:border-ink-soft hover:text-ink"
        >
          {t("reminders.cancel")}
        </button>
        <Button onClick={onConfirm} disabled={!title.trim()}>
          {t("reminders.set")}
        </Button>
      </div>
    </div>
  );
}

/** More than one reminder matched. The user picks; nothing was changed. */
function ChooseOne({
  preview,
  onPick,
  onCancel,
}: {
  preview: Preview;
  onPick: (id: string) => void;
  onCancel: () => void;
}) {
  const t = useEnglishT();
  return (
    <div className="flex flex-col gap-3">
      <p className="text-[14px] font-medium text-ink">
        {t("reminders.whichOne")}
      </p>
      <p className="text-[13px] text-ink-soft">{t("reminders.ambiguous")}</p>
      <div className="flex flex-col gap-2">
        {preview.matches.map((match) => (
          <button
            key={match.id}
            type="button"
            onClick={() => onPick(match.id)}
            className="flex flex-col items-start gap-0.5 rounded-lg border border-rule px-3 py-2 text-left transition-colors hover:border-accent"
          >
            <span className="text-[14px] font-medium text-ink">
              {match.title}
            </span>
            <span className="text-[12px] text-ink-soft">{match.due_label}</span>
          </button>
        ))}
      </div>
      <button
        type="button"
        onClick={onCancel}
        className="self-start text-[13px] text-ink-soft transition-colors hover:text-ink"
      >
        {t("reminders.cancel")}
      </button>
    </div>
  );
}

function Section({
  heading,
  empty,
  reminders,
  loading,
  onAct,
}: {
  heading: string;
  empty: string;
  reminders: Reminder[];
  loading: boolean;
  onAct: (
    id: string,
    action: "complete" | "snooze" | "cancel" | "pause" | "resume",
  ) => void;
}) {
  return (
    <section className="flex flex-col gap-2">
      <h3 className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-soft">
        {heading}
      </h3>
      {loading ? (
        <p className="text-[13px] text-ink-soft">…</p>
      ) : reminders.length === 0 ? (
        <p className="text-[13px] text-ink-soft">{empty}</p>
      ) : (
        reminders.map((reminder) => (
          <Row key={reminder.id} reminder={reminder} onAct={onAct} />
        ))
      )}
    </section>
  );
}

function Row({
  reminder,
  onAct,
}: {
  reminder: Reminder;
  onAct: (
    id: string,
    action: "complete" | "snooze" | "cancel" | "pause" | "resume",
  ) => void;
}) {
  const t = useEnglishT();
  return (
    <div className="flex items-start justify-between gap-3 rounded-lg border border-rule px-3 py-2">
      <div className="flex min-w-0 flex-col gap-0.5">
        <span className="truncate text-[14px] font-medium text-ink">
          {reminder.title}
        </span>
        <span className="text-[12px] text-ink-soft">
          {reminder.due_label}
          {reminder.recurrence ? ` · ${reminder.recurrence.label}` : ""}
          {reminder.status === "paused" ? ` · ${t("reminders.paused")}` : ""}
          {reminder.snoozed ? ` · ${t("reminders.snoozed")}` : ""}
        </span>
      </div>
      <div className="flex shrink-0 items-center gap-1">
        <RowAction
          label={t("reminders.done")}
          onClick={() => onAct(reminder.id, "complete")}
        />
        <RowAction
          label={t("reminders.snooze")}
          onClick={() => onAct(reminder.id, "snooze")}
        />
        {reminder.recurrence && (
          <RowAction
            label={
              reminder.status === "paused"
                ? t("reminders.resume")
                : t("reminders.pause")
            }
            onClick={() =>
              onAct(
                reminder.id,
                reminder.status === "paused" ? "resume" : "pause",
              )
            }
          />
        )}
        <RowAction
          label={t("reminders.cancel")}
          onClick={() => onAct(reminder.id, "cancel")}
        />
      </div>
    </div>
  );
}

function RowAction({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="rounded-full border border-rule px-2 py-0.5 text-[11.5px] text-ink-soft transition-colors hover:border-accent hover:text-ink"
    >
      {label}
    </button>
  );
}

function RecordingStage({
  level,
  elapsed,
  onCancel,
  onFinish,
}: {
  level: number;
  elapsed: number;
  onCancel: () => void;
  onFinish: () => void;
}) {
  const t = useEnglishT();
  const BARS = 32;
  return (
    <div className="flex flex-col items-center gap-4 py-2">
      <div className="flex h-12 items-center gap-[3px]" aria-hidden>
        {Array.from({ length: BARS }, (_, index) => {
          const distance = Math.abs(index - BARS / 2) / (BARS / 2);
          const height = Math.max(3, level * 44 * (1 - distance * 0.6));
          return (
            <span
              key={index}
              className="w-[3px] rounded-full bg-accent transition-[height] duration-75"
              style={{ height: `${height}px` }}
            />
          );
        })}
      </div>
      <p className="font-mono text-[13px] tabular-nums text-ink-mid">
        {t("reminders.listening")} · {formatDuration(elapsed)}
      </p>
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={onCancel}
          className="rounded-full border border-rule px-4 py-1.5 text-[13px] text-ink-mid transition-colors hover:border-ink-soft hover:text-ink"
        >
          {t("reminders.cancel")}
        </button>
        <Button onClick={onFinish}>{t("reminders.understand")}</Button>
      </div>
    </div>
  );
}

function Working({ label }: { label: string }) {
  return (
    <div className="flex items-center gap-3 py-3" aria-busy="true">
      <span
        aria-hidden
        className="size-4 animate-spin rounded-full border-2 border-rule border-t-accent"
      />
      <p className="text-[13.5px] text-ink-mid">{label}</p>
    </div>
  );
}

function MicIcon({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      aria-hidden
    >
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M6 11a6 6 0 0 0 12 0M12 17v4" strokeLinecap="round" />
    </svg>
  );
}
