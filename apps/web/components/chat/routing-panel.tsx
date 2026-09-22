'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import type { components } from '@toktok/api-client';

import { Button } from '@/components/ui/button';
import { api, errorMessage } from '@/lib/api';
import { useEnglishT, type Translator } from '@/lib/i18n';
import { RecorderError, VoiceRecorder, formatDuration } from '@/lib/recorder';

type Routing = components['schemas']['RoutingOut'];
type Target = components['schemas']['RoutingTargetOut'];
type RoutingCandidate = components['schemas']['RoutingCandidateOut'];
type Transcript = components['schemas']['TranscriptOut'];

/**
 * Where a spoken sentence becomes an addressed message.
 *
 * The rule this interface exists to serve: **nothing is delivered to someone
 * the speaker did not clearly name.** So the recipients are shown *before*
 * anything is sent, each with the confidence behind it, and a name the
 * resolver could not settle is a tappable question rather than a guess.
 *
 * When every name did resolve, the message sends on its own — and a countdown
 * offers it back. Speaking should feel fast; it should not feel irreversible.
 *
 * The stages are separate on purpose. Hearing, understanding and delivering
 * fail in different ways, and a person who can see which one is happening can
 * tell "it did not catch my words" apart from "it does not know that name".
 */
type Stage =
  | 'idle'
  | 'recording'
  | 'transcribing'
  | 'review'
  | 'analysing'
  | 'deciding'
  | 'sending'
  | 'sent';

// Built per render rather than held as a module constant: the titles belong
// to whoever is reading them, and the module is loaded once for everyone.
const titles = (t: Translator): Record<Stage, string> => ({
  idle: t('voice.title.idle'),
  recording: t('voice.title.recording'),
  transcribing: t('voice.title.transcribing'),
  review: t('voice.title.review'),
  analysing: t('voice.title.analysing'),
  deciding: t('voice.title.deciding'),
  sending: t('voice.title.sending'),
  sent: t('voice.title.sent'),
});

export function RoutingPanel({
  initialTranscript,
  onClose,
  onDelivered,
}: {
  initialTranscript?: string;
  onClose: () => void;
  onDelivered: () => void;
}) {
  const t = useEnglishT();
  const T = titles(t);

  const [stage, setStage] = useState<Stage>(initialTranscript ? 'review' : 'idle');
  const [transcript, setTranscript] = useState(initialTranscript ?? '');
  const [heard, setHeard] = useState<Transcript | null>(null);
  const [routing, setRouting] = useState<Routing | null>(null);
  const [chosen, setChosen] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [undoLeft, setUndoLeft] = useState(0);
  const [sentRoutingId, setSentRoutingId] = useState<string | null>(null);

  // Recording
  const [level, setLevel] = useState(0);
  const [elapsed, setElapsed] = useState(0);
  const recorder = useRef<VoiceRecorder | null>(null);
  const ticker = useRef<ReturnType<typeof setInterval> | null>(null);
  const countdown = useRef<ReturnType<typeof setInterval> | null>(null);

  const stopCountdown = useCallback(() => {
    if (countdown.current) clearInterval(countdown.current);
    countdown.current = null;
  }, []);

  const stopTicker = useCallback(() => {
    if (ticker.current) clearInterval(ticker.current);
    ticker.current = null;
  }, []);

  // The microphone must be released whether this closed cleanly or not —
  // otherwise the browser's recording indicator stays lit after the dialog
  // has gone.
  useEffect(
    () => () => {
      recorder.current?.cancel();
      recorder.current = null;
      stopTicker();
      stopCountdown();
    },
    [stopTicker, stopCountdown],
  );

  // --- capture -------------------------------------------------------------
  async function startRecording() {
    setError(null);
    const instance = new VoiceRecorder();
    try {
      await instance.start(setLevel);
    } catch (cause) {
      setError(
        cause instanceof RecorderError ? cause.message : t('voice.errorStart'),
      );
      return;
    }
    recorder.current = instance;
    setElapsed(0);
    setStage('recording');
    const startedAt = Date.now();
    stopTicker();
    ticker.current = setInterval(() => setElapsed(Date.now() - startedAt), 200);
  }

  function cancelRecording() {
    recorder.current?.cancel();
    recorder.current = null;
    stopTicker();
    setLevel(0);
    setStage('idle');
  }

  async function finishRecording() {
    const instance = recorder.current;
    if (!instance) return;
    stopTicker();
    setLevel(0);
    setStage('transcribing');

    let blob: Blob;
    let mimeType: string;
    try {
      const result = await instance.stop();
      blob = result.blob;
      mimeType = result.mimeType;
    } catch {
      recorder.current = null;
      setStage('idle');
      setError(t('voice.errorSave'));
      return;
    }
    recorder.current = null;

    const extension = mimeType.split('/')[1]?.split(';')[0] ?? 'webm';
    const result = await api.POST('/v1/ai/transcribe', {
      // openapi-fetch drops its JSON content type when the serialiser
      // returns FormData, so the browser sets the multipart boundary.
      body: {} as never,
      bodySerializer: () => {
        const form = new FormData();
        form.append('audio', blob, `utterance.${extension}`);
        return form;
      },
    });

    if (result.error || !result.data) {
      setStage('review');
      setError(errorMessage(result.error, t('voice.errorTranscribe')));
      return;
    }

    const transcribed = result.data as Transcript;
    setHeard(transcribed);

    if (transcribed.stub) {
      // No engine is configured. Showing placeholder text as though someone
      // had said it would be a lie the rest of the pipeline then acts on, so
      // the words are asked for instead.
      setTranscript('');
      setStage('review');
      return;
    }

    const english = transcribed.text.trim();
    if (!english) {
      // Silence, or speech the engine could not make out. Without this the
      // panel sits on "Making out the words" for ever, because `analyse`
      // declines an empty transcript and never moves the stage on.
      setTranscript('');
      setStage('review');
      setError(t('voice.errorHeardNothing'));
      return;
    }

    setTranscript(english);
    await analyse(english);
  }

  // --- understanding -------------------------------------------------------
  async function analyse(text: string) {
    const spoken = text.trim();
    if (!spoken) return;

    setStage('analysing');
    setError(null);
    const result = await api.POST('/v1/ai/route', {
      // `language` records what was *spoken*, for the audit trail. The
      // transcript itself is English whatever that value says.
      body: { transcript: spoken, language: heard?.language ?? null },
    });

    if (result.error || !result.data) {
      setStage('review');
      setError(errorMessage(result.error, t('voice.errorRoute')));
      return;
    }

    const next = result.data as Routing;
    setRouting(next);
    // Pre-select the leading candidate so an ambiguous result is one tap
    // from correct rather than a blank form — but only where the resolver
    // actually had an opinion. An `unresolved` target is accompanied by a
    // roster of people it could not choose between, and arming Send with
    // whoever happens to sit at the top of that list is how a message
    // reaches a stranger. Those stay unselected on purpose.
    setChosen(
      Object.fromEntries(
        next.targets
          .filter((t) => t.candidates.length > 0 && t.decision !== 'unresolved')
          .map((t) => [t.spoken, t.candidates[0]!.target_id]),
      ),
    );

    if (next.requires_confirmation) {
      setStage('deciding');
      return;
    }
    await send(next);
  }

  // --- delivery ------------------------------------------------------------
  async function send(current: Routing) {
    setStage('sending');
    setError(null);
    const result = await api.POST('/v1/ai/routings/{routing_id}/send', {
      params: { path: { routing_id: current.id } },
    });

    if (result.error || !result.data) {
      setStage('deciding');
      setError(errorMessage(result.error, t('voice.errorSend')));
      return;
    }

    onDelivered();
    setSentRoutingId(current.id);
    // The undo window. Long enough to notice, short enough that the recipient
    // has probably not replied yet. Set before the stage, so there is no
    // ordering in which the window reads as already expired.
    setUndoLeft(result.data.undo_seconds);
    setStage('sent');
    stopCountdown();
    // Only the number moves here. Closing the dialog is a side effect, and a
    // side effect inside a state updater runs during render — React then
    // reports the parent being updated while this component renders.
    countdown.current = setInterval(() => {
      setUndoLeft((left) => Math.max(0, left - 1));
    }, 1000);
  }

  async function confirm() {
    if (!routing) return;
    const targetIds = routing.targets
      .map((t) => chosen[t.spoken])
      .filter((value): value is string => Boolean(value));

    if (targetIds.length === 0) {
      setError(t('voice.errorChoose'));
      return;
    }

    setStage('sending');
    setError(null);
    const result = await api.POST('/v1/ai/routings/{routing_id}/confirm', {
      params: { path: { routing_id: routing.id } },
      body: { target_ids: targetIds, message_body: routing.message_body || transcript },
    });

    if (result.error || !result.data) {
      setStage('deciding');
      setError(errorMessage(result.error, t('voice.errorSend')));
      return;
    }
    onDelivered();
    onClose();
  }

  async function undo() {
    if (!sentRoutingId) return;
    stopCountdown();
    setStage('sending');
    await api.POST('/v1/ai/routings/{routing_id}/undo', {
      params: { path: { routing_id: sentRoutingId } },
    });
    onDelivered();
    onClose();
  }

  // The window has closed: the message stands, and so the dialog goes.
  useEffect(() => {
    if (stage !== 'sent' || undoLeft > 0) return;
    stopCountdown();
    onClose();
  }, [stage, undoLeft, stopCountdown, onClose]);

  const busy = stage === 'sending' || stage === 'analysing' || stage === 'transcribing';

  // Names still waiting on an answer. Every one of them has to have somebody
  // behind it before this can be sent anywhere.
  const undecided = (routing?.targets ?? []).filter((target) => !chosen[target.spoken]);

  // --- sent, counting down -------------------------------------------------
  if (stage === 'sent' && sentRoutingId) {
    const names = routing?.targets
      .map((t) => t.candidates.find((c) => c.target_id === chosen[t.spoken])?.display_name)
      .filter(Boolean)
      .join(', ');

    return (
      <Shell onClose={onClose} title={T.sent}>
        <div className="tt-rise flex items-center justify-between gap-4 rounded-lg border border-accent bg-accent-wash px-4 py-3">
          <div className="flex items-center gap-2.5">
            <SuccessMark />
            <p className="text-[14px] text-ink">
              {t('voice.deliveredTo')} <strong>{names}</strong>
            </p>
          </div>
          <button
            type="button"
            onClick={() => void undo()}
            className="shrink-0 font-semibold text-accent-ink underline-offset-4 transition-colors hover:underline"
          >
            {t('voice.undo', { count: undoLeft })}
          </button>
        </div>
      </Shell>
    );
  }

  return (
    <Shell onClose={onClose} title={T[stage]}>
      {stage === 'idle' && (
        <MicStage onStart={() => void startRecording()} onType={() => setStage('review')} />
      )}

      {stage === 'recording' && (
        <RecordingStage
          level={level}
          elapsed={elapsed}
          onCancel={cancelRecording}
          onFinish={() => void finishRecording()}
        />
      )}

      {stage === 'transcribing' && (
        <Working label={t('voice.transcribingLabel')} detail={t('voice.transcribingDetail')} />
      )}

      {stage === 'analysing' && (
        <Working
          label={t('voice.analysingLabel')}
          detail={t('voice.analysingDetail')}
        />
      )}

      {/* Only while reviewing. Once the routing has resolved, the screen shows
          the recipient and the message that will actually be delivered —
          nothing else. Leaving the whole utterance on screen beside them
          ("Send this message to Abhilash, tell him ...") invites the reader to
          check the wrong text: the sentence they spoke is not the sentence
          anyone receives. */}
      {stage === 'review' && (
        <>
          <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
            {t('voice.whatYouSaid')}
            <textarea
              value={transcript}
              onChange={(event) => setTranscript(event.target.value)}
              rows={3}
              autoFocus
              placeholder={t('voice.transcriptPlaceholder')}
              aria-label={t('voice.transcriptLabel')}
              className="resize-none rounded-lg border border-rule bg-ground px-3 py-2 text-[14px] font-normal text-ink transition-colors placeholder:text-ink-soft/70 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
            />
            <span className="text-[12px] font-normal text-ink-soft">
              {heard?.stub
                ? t('voice.hintStub')
                : heard
                  ? t('voice.hintHeard')
                  : t('voice.hintTyped')}
            </span>
          </label>

          {heard && !heard.stub && <HeardBadge heard={heard} />}

          <div className="flex items-center gap-2">
            <Button onClick={() => void analyse(transcript)} disabled={!transcript.trim()}>
              {t('voice.analyse')}
            </Button>
            <button
              type="button"
              onClick={() => void startRecording()}
              className="flex items-center gap-1.5 rounded-full border border-rule px-3 py-1.5 text-[13px] text-ink-mid transition-colors hover:border-accent hover:text-ink"
            >
              <MicIcon className="size-3.5" />
              {t('voice.sayItAgain')}
            </button>
          </div>
        </>
      )}

      {routing && (stage === 'deciding' || stage === 'sending') && (
        <>
          {routing.message_body && (
            <div className="flex flex-col gap-1 rounded-lg border border-rule bg-ground px-3 py-2">
              <span className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-soft">
                {t('voice.theMessage')}
              </span>
              <p className="text-[14px] text-ink">{routing.message_body}</p>
            </div>
          )}

          {routing.targets.length === 0 && (
            <p className="rounded-lg border border-rule bg-ground px-3 py-2 text-[13.5px] text-ink-soft">
              {t('voice.noRecipient')}
            </p>
          )}

          {routing.targets.length > 0 && (
            <span className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-soft">
              {routing.targets.length === 1 ? t('voice.recipient') : t('voice.recipients')}
            </span>
          )}

          <div className="flex flex-col gap-3">
            {routing.targets.map((target) => (
              <TargetRow
                key={target.spoken}
                target={target}
                chosenId={chosen[target.spoken]}
                onChoose={(id) => setChosen((c) => ({ ...c, [target.spoken]: id }))}
              />
            ))}
          </div>

          {routing.targets.length > 0 && (
            <div className="flex items-center justify-end gap-3">
              {undecided.length > 0 && (
                <span className="mr-auto text-[12.5px] text-ink-soft">
                  {t('voice.chooseFirst')}
                </span>
              )}
              <Button variant="ghost" onClick={onClose}>
                {t('voice.cancel')}
              </Button>
              {/* Refused rather than attempted. Sending with a name still
                  unanswered used to reach the server and come back as
                  "you cannot send to those recipients", which reads as a
                  permissions problem rather than an unfinished form. */}
              <Button
                onClick={() => void confirm()}
                loading={stage === 'sending'}
                disabled={undecided.length > 0}
              >
                {busy ? t('voice.sending') : t('voice.send')}
              </Button>
            </div>
          )}
        </>
      )}

      {error && (
        <p role="alert" className="tt-rise flex items-start gap-2 text-[13px] text-danger">
          <WarningMark />
          <span>{error}</span>
        </p>
      )}
    </Shell>
  );
}

/**
 * The resting state: one microphone, and nothing else competing with it.
 *
 * This is the product's primary control, so it is the largest thing in the
 * dialog rather than a button in a row of buttons.
 */
function MicStage({ onStart, onType }: { onStart: () => void; onType: () => void }) {
  const t = useEnglishT();
  return (
    <div className="flex flex-col items-center gap-4 py-4">
      <button
        type="button"
        onClick={onStart}
        aria-label={t('voice.startRecording')}
        className="group relative flex size-20 items-center justify-center rounded-full bg-accent text-surface shadow-lg transition-transform duration-200 hover:scale-105 focus:outline-none focus-visible:ring-4 focus-visible:ring-accent/30 active:scale-95"
      >
        <span
          aria-hidden
          className="absolute inset-0 rounded-full bg-accent opacity-0 transition-opacity duration-200 group-hover:opacity-25 group-hover:blur-md"
        />
        <MicIcon className="relative size-8" />
      </button>

      <div className="flex flex-col items-center gap-1 text-center">
        <p className="text-[14px] font-medium text-ink">{t('voice.micPrompt')}</p>
        <p className="max-w-[22rem] text-[13px] text-ink-soft">{t('voice.micExample')}</p>
      </div>

      {/* A microphone can be missing, muted or refused, and speech recognition
          may not be configured at all. None of those should be a dead end —
          the routing works the same on typed words. */}
      <button
        type="button"
        onClick={onType}
        className="text-[13px] text-ink-soft underline-offset-4 transition-colors hover:text-ink hover:underline"
      >
        {t('voice.typeInstead')}
      </button>
    </div>
  );
}

/**
 * Listening.
 *
 * Bars are driven by the analyser's live level, so they respond to the
 * speaker's own voice — which is how someone knows the microphone is working
 * before they have talked into nothing for ten seconds.
 */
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
  const BARS = 40;
  return (
    <div className="flex flex-col items-center gap-5 py-2">
      <div className="relative flex size-20 items-center justify-center">
        <span aria-hidden className="tt-halo absolute inset-0 rounded-full bg-accent" />
        <span
          aria-hidden
          className="absolute inset-0 rounded-full bg-accent/15"
          style={{ transform: `scale(${1 + level * 0.35})`, transition: 'transform 80ms linear' }}
        />
        <button
          type="button"
          onClick={onFinish}
          aria-label={t('voice.stopRecording')}
          className="relative flex size-16 items-center justify-center rounded-full bg-danger text-surface shadow-lg transition-transform duration-150 hover:scale-105 active:scale-95"
        >
          <span aria-hidden className="size-5 rounded-[4px] bg-surface" />
        </button>
      </div>

      <div className="flex h-12 w-full items-center justify-center gap-[3px]" aria-hidden>
        {Array.from({ length: BARS }, (_, index) => {
          // A gentle envelope so the middle of the bank reacts most, which
          // reads as a voice rather than a level meter.
          const envelope = Math.sin((index / (BARS - 1)) * Math.PI) * 0.6 + 0.4;
          const height = Math.max(8, Math.min(100, level * envelope * 160));
          return (
            <span
              key={index}
              className="w-[3px] rounded-full bg-accent transition-[height] duration-75"
              style={{ height: `${height}%` }}
            />
          );
        })}
      </div>

      <span className="font-mono text-[13px] tabular-nums text-accent-ink">
        {formatDuration(elapsed)}
      </span>
      <span aria-live="polite" className="sr-only">
        {t('voice.recordingStatus', { time: formatDuration(elapsed) })}
      </span>

      <div className="flex items-center gap-2">
        <Button variant="ghost" onClick={onCancel}>
          {t('voice.cancel')}
        </Button>
        <Button onClick={onFinish}>{t('voice.done')}</Button>
      </div>
    </div>
  );
}

/** The two waiting states. Named, because they fail differently. */
function Working({ label, detail }: { label: string; detail: string }) {
  return (
    <div className="flex flex-col items-center gap-3 py-8" role="status" aria-live="polite">
      <div className="flex items-end gap-1.5" aria-hidden>
        {[0, 1, 2].map((index) => (
          <span
            key={index}
            className="tt-dot size-2 rounded-full bg-accent"
            style={{ animationDelay: `${index * 0.15}s` }}
          />
        ))}
      </div>
      <p className="text-[14px] font-medium text-ink">{label}</p>
      <p className="text-[13px] text-ink-soft">{detail}</p>
    </div>
  );
}

/** What the recogniser heard, and how sure it was. Shown, not hidden. */
function HeardBadge({ heard }: { heard: Transcript }) {
  const t = useEnglishT();
  return (
    <div className="flex items-center gap-2 text-[12px] text-ink-soft">
      <span className="font-mono text-[10.5px] uppercase tracking-[0.12em]">{t('voice.heard')}</span>
      {/* The language that was *spoken*, named in English. A person who said
          something in Telugu should be told it was understood as Telugu —
          that is reassurance, not a sample of their words. The raw tag
          ("te-IN") said the same thing in a form nobody reads.

          The confidence figure that used to sit here is gone: Sarvam reports
          how sure it is about *which language* was spoken, not about the
          words, and showing it beside a transcript read as accuracy. */}
      <span className="rounded-full border border-rule px-2 py-0.5">{heard.language_name}</span>
    </div>
  );
}

/**
 * One name the speaker said.
 *
 * A confident match is a settled chip. An ambiguous one is a row of choices,
 * because the honest thing to show when two people match equally well is
 * both of them.
 */
function TargetRow({
  target,
  chosenId,
  onChoose,
}: {
  target: Target;
  chosenId?: string;
  onChoose: (id: string) => void;
}) {
  const t = useEnglishT();
  const settled = target.decision === 'confident';

  return (
    <div className="tt-rise flex flex-col gap-1.5">
      <div className="flex items-baseline gap-2">
        <span className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-soft">
          {t('voice.heard')}
        </span>
        <span className="text-[13.5px] font-semibold text-ink">“{target.spoken}”</span>
        {!settled && <span className="text-[12px] text-accent-ink">{target.reason}</span>}
      </div>

      {target.candidates.length === 0 ? (
        <p className="text-[13px] text-danger">{t('voice.noMatch')}</p>
      ) : (
        <div className="flex flex-wrap gap-1.5">
          {target.decision === 'unresolved' && (
            <p className="w-full text-[12.5px] text-ink-soft">{t('voice.pickInstead')}</p>
          )}
          {target.candidates.map((candidate) => (
            <Chip
              key={candidate.target_id}
              candidate={candidate}
              selected={candidate.target_id === chosenId}
              settled={settled}
              onSelect={() => onChoose(candidate.target_id)}
            />
          ))}
        </div>
      )}
    </div>
  );
}

function Chip({
  candidate,
  selected,
  settled,
  onSelect,
}: {
  candidate: RoutingCandidate;
  selected: boolean;
  settled: boolean;
  onSelect: () => void;
}) {
  const percent = Math.round(candidate.confidence * 100);
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      // The confidence is shown, not hidden. Someone deciding whether to
      // trust a suggestion deserves to know how sure it actually is.
      title={Object.entries(candidate.signals)
        .map(([name, value]) => `${name} ${value}`)
        .join(' · ')}
      className={[
        'flex items-center gap-2 rounded-full border px-3 py-1.5 text-[13px] transition-all duration-150 hover:-translate-y-px',
        selected
          ? 'border-accent bg-accent-wash text-ink'
          : 'border-rule bg-surface text-ink-mid hover:border-accent',
      ].join(' ')}
    >
      {candidate.target_type === 'group' && (
        <svg viewBox="0 0 24 24" className="size-3.5" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
          <circle cx="9" cy="8" r="3" />
          <path d="M3 20a6 6 0 0 1 12 0M16 11a3 3 0 1 0 0-6M18 20a6 6 0 0 0-3-5.2" strokeLinecap="round" />
        </svg>
      )}
      <span className="font-medium">{candidate.display_name}</span>
      <span
        className={`font-mono text-[10.5px] tabular-nums ${settled ? 'text-success' : 'text-ink-soft'}`}
      >
        {percent}%
      </span>
    </button>
  );
}

function MicIcon({ className = '' }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      aria-hidden
    >
      <rect x="9" y="2.5" width="6" height="11" rx="3" />
      <path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21" />
    </svg>
  );
}

function SuccessMark() {
  return (
    <svg
      viewBox="0 0 24 24"
      className="size-5 shrink-0 text-success"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      <path d="m4 12.5 5 5L20 6.5" />
    </svg>
  );
}

function WarningMark() {
  return (
    <svg
      viewBox="0 0 24 24"
      className="mt-px size-4 shrink-0"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      aria-hidden
    >
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7.5v5M12 16.2v.3" />
    </svg>
  );
}

function Shell({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: React.ReactNode;
}) {
  const t = useEnglishT();
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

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
        aria-label={title}
        className="tt-rise flex w-full max-w-[30rem] flex-col gap-4 rounded-xl border border-rule bg-surface p-6 shadow-lg"
      >
        <div className="flex items-center justify-between">
          <h2 className="text-[18px] font-bold tracking-tight text-ink">{title}</h2>
          <button
            type="button"
            onClick={onClose}
            className="text-[13px] text-ink-soft transition-colors hover:text-ink"
          >
            {t('voice.close')}
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
