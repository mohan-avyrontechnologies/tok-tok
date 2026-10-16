'use client';

/**
 * Meetings and calls, in one place.
 *
 * One section rather than two: they are one object — audio, then a
 * transcript, then what was agreed — and only the provenance differs. A
 * filter says that better than a second near-identical screen that drifts
 * out of step with the first.
 *
 * Two states in one route, like Documents: the list, and one recording
 * opened. Opening is state rather than a route because returning to the
 * list is the common move.
 *
 * Calls have no recorder and say why. No app may record a cellular call on
 * Android, and iOS does not allow it at all — so calls arrive by being shared
 * into the Android app from whatever the phone's own dialer recorded, and the
 * empty state here says so. Somebody planning around that should learn it
 * here rather than after waiting for a feature that is not coming.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import type { components } from '@toktok/api-client';

import {
  LANGUAGES as LANGUAGE_CHOICES,
  languageLabel,
  normaliseLanguage,
  sameLanguage,
} from '@toktok/contracts';

import { Empty, SectionPage } from '@/components/nav/section-page';
import { Button } from '@/components/ui/button';
import { api } from '@/lib/api';
import {
  formatDuration,
  useRecordings,
  type Recording,
} from '@/lib/recordings';
import { useObligationsUi } from '@/lib/use-obligations-ui';
import { useAuth } from '@/lib/auth';

const FILTERS = ['All', 'Meetings', 'Calls'] as const;
type Filter = (typeof FILTERS)[number];

/**
 * What the transcript and the summary come back in, which need not be what
 * was spoken.
 *
 * From the shared list rather than a copy, and labelled in each language's
 * own script — "Telugu" is no use to somebody looking for తెలుగు, which is
 * exactly who this control is for.
 */
const LANGUAGES = LANGUAGE_CHOICES.map((choice) => ({
  code: choice.tag,
  label: choice.nativeName,
}));

export default function RecordingsPage() {
  const flow = useRecordings();
  const [filter, setFilter] = useState<Filter>('All');
  // The language this person chose, not English.
  //
  // It defaulted to 'en-IN' for everybody, so a Telugu speaker's meetings came
  // back in English however their profile was set — the setting existed and
  // this page ignored it. `default_recording_language` is the explicit
  // "recordings specifically" preference when they have set one; otherwise the
  // language they read the app in is a far better guess than English.
  const { user } = useAuth();
  const [language, setLanguage] = useState<string>(() =>
    normaliseLanguage(user?.default_recording_language ?? user?.preferred_language),
  );
  const [open, setOpen] = useState<Recording | null>(null);

  const show = useCallback(
    async (id: string) => {
      const full = await flow.open(id);
      if (full) setOpen(full);
    },
    [flow],
  );

  if (open) {
    return <Detail recording={open} flow={flow} onBack={() => setOpen(null)} onReload={show} />;
  }

  const visible = flow.recordings.filter((recording) =>
    filter === 'All' ? true : filter === 'Meetings' ? recording.kind === 'meeting' : recording.kind === 'call',
  );

  return (
    <SectionPage
      title="Recordings"
      subtitle="Meetings and calls, with transcripts and what was agreed."
      action={
        filter !== 'Calls' ? (
          <Recorder flow={flow} language={language} onLanguage={setLanguage} />
        ) : undefined
      }
    >
      <div className="flex gap-2" role="tablist" aria-label="Filter recordings">
        {FILTERS.map((option) => (
          <button
            key={option}
            type="button"
            role="tab"
            aria-selected={filter === option}
            onClick={() => setFilter(option)}
            className={[
              'rounded-full border px-4 py-1.5 text-sm transition-colors',
              filter === option
                ? 'border-accent bg-accent-wash font-medium text-accent'
                : 'border-rule text-ink-soft hover:text-ink-mid',
            ].join(' ')}
          >
            {option}
          </button>
        ))}
      </div>

      {flow.error && <p className="text-sm text-danger">{flow.error}</p>}

      {filter === 'Calls' && visible.length === 0 ? (
        <Empty
          title="Calls come in from your phone"
          hint="Android does not let any app record a cellular call, so Tok-Tok does not try. Record it with your phone's own dialer, then share the recording into Tok-Tok on Android — it appears here with the same transcript, speakers, summary and action items as a meeting."
        />
      ) : flow.loading ? (
        <p className="text-sm text-ink-soft">Loading…</p>
      ) : visible.length === 0 ? (
        <Empty
          title="No recordings yet"
          hint="Record a meeting and it comes back with a transcript, a summary, the important points and any action items — in the language you choose."
        />
      ) : (
        <ul className="flex flex-col gap-2">
          {visible.map((recording) => (
            <li key={recording.id}>
              <button
                type="button"
                onClick={() => void show(recording.id)}
                className="flex w-full flex-col items-start gap-1 rounded-xl border border-rule bg-surface p-4 text-left transition-colors hover:border-accent"
              >
                <span className="flex w-full items-center gap-2">
                  <span className="min-w-0 flex-1 truncate text-sm font-semibold text-ink">
                    {recording.title}
                  </span>
                  <StatusPill recording={recording} />
                </span>
                <span className="line-clamp-2 text-xs text-ink-soft">
                  {recording.status === 'ready'
                    ? (recording.summary ?? 'Transcribed.')
                    : recording.status === 'failed'
                      ? (recording.error ?? 'Could not be read.')
                      : 'Being read…'}
                </span>
                <span className="text-[11px] text-ink-soft">
                  {[
                    recording.duration_ms ? formatDuration(recording.duration_ms) : null,
                    new Date(recording.created_at).toLocaleString(),
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </SectionPage>
  );
}

function StatusPill({ recording }: { recording: Recording }) {
  if (recording.status === 'ready') return null;
  const label =
    recording.status === 'failed'
      ? 'Failed'
      : recording.status === 'pending'
        ? 'Not uploaded'
        : 'Reading…';
  return (
    <span
      className={[
        'shrink-0 rounded-full px-2 py-0.5 text-[10px] font-semibold',
        recording.status === 'failed'
          ? 'bg-danger-wash text-danger'
          : 'bg-accent-wash text-accent',
      ].join(' ')}
    >
      {label}
    </span>
  );
}

function Recorder({
  flow,
  language,
  onLanguage,
}: {
  flow: ReturnType<typeof useRecordings>;
  language: string;
  onLanguage: (code: string) => void;
}) {
  if (flow.stage === 'saving') {
    return <Button disabled>Saving…</Button>;
  }

  if (flow.stage === 'recording') {
    return (
      <div className="flex items-center gap-2">
        <span className="flex items-center gap-2 text-sm tabular-nums text-ink">
          {/* The dot tracks the microphone, so somebody can see it is
              hearing them rather than trusting that it is. */}
          <span
            className="size-2.5 rounded-full bg-danger"
            style={{ opacity: 0.45 + Math.min(flow.level, 1) * 0.55 }}
            aria-hidden
          />
          {formatDuration(flow.elapsedMs)}
        </span>
        <Button onClick={() => void flow.stop(language)}>Stop</Button>
        <button
          type="button"
          onClick={() => void flow.cancel()}
          className="text-xs text-ink-soft hover:text-danger"
        >
          Discard
        </button>
      </div>
    );
  }

  return (
    <div className="flex items-center gap-2">
      <select
        value={language}
        onChange={(event) => onLanguage(event.target.value)}
        aria-label="Language for the summary"
        className="rounded-lg border border-rule bg-surface px-2 py-1.5 text-xs text-ink-mid"
      >
        {LANGUAGES.map((option) => (
          <option key={option.code} value={option.code}>
            {option.label}
          </option>
        ))}
      </select>
      <Button onClick={() => void flow.start()}>Record a meeting</Button>
    </div>
  );
}

function Detail({
  recording,
  flow,
  onBack,
  onReload,
}: {
  recording: Recording;
  flow: ReturnType<typeof useRecordings>;
  onBack: () => void;
  onReload: (id: string) => Promise<void>;
}) {
  const { user } = useAuth();
  const [audio, setAudio] = useState<string | null>(null);
  const [retrying, setRetrying] = useState(false);
  const player = useRef<HTMLAudioElement | null>(null);

  // Which language the written half is shown in. Starts as the one it was
  // read in, which always exists and never needs fetching — then moves to
  // this person's own language a moment later, see below.
  const [shown, setShown] = useState(recording.language);
  const [translating, setTranslating] = useState(false);
  const [speaking, setSpeaking] = useState(false);

  /**
   * The summary, points and actions as they should appear right now.
   *
   * Falls back to the original whenever a translation has not arrived, so the
   * screen is never empty while one is being fetched — a person switching
   * language should see the old words replaced, not a blank.
   */
  const reading = useMemo(() => {
    const translated = recording.translations?.[shown];
    return {
      summary: translated?.summary ?? recording.summary ?? '',
      key_points: translated?.key_points ?? recording.key_points ?? [],
      action_items: translated?.action_items ?? recording.action_items ?? [],
      // The transcript follows the reader's language too, which it did not
      // used to. Falls back to the spoken words when there is no translation
      // — not fetched yet, or too long to translate — which is the behaviour
      // that used to be the only behaviour.
      segments: translated?.segments ?? recording.segments ?? [],
    };
  }, [recording, shown]);

  // Whether what is on screen is a rendering rather than the spoken words.
  // False when `shown` is the recorded language, so the control never offers
  // to show the original of the original.
  const transcriptIsTranslated = Boolean(recording.translations?.[shown]?.segments);
  const [spokenTranscript, setSpokenTranscript] = useState(false);
  const segments =
    spokenTranscript || !transcriptIsTranslated ? (recording.segments ?? []) : reading.segments;

  const chooseLanguage = useCallback(
    async (tag: string) => {
      setShown(tag);
      if (recording.translations?.[tag]) return;

      // Asking for the language the summary is already in is usually nothing
      // to do — unless the conversation was not in that language. Somebody
      // can hold a Telugu conversation with the English chip selected, and
      // the transcript then needs translating even though the summary does
      // not. `spoken_language` is null for anything read before the question
      // was asked, and null means unknown rather than "the same": unknown
      // spends no model call, and re-reading the recording is how to find
      // out.
      const spoken = recording.spoken_language;
      if (sameLanguage(tag, recording.language) && (!spoken || sameLanguage(spoken, tag))) {
        return;
      }

      setTranslating(true);
      await flow.translate(recording.id, tag);
      setTranslating(false);
    },
    [flow, recording.id, recording.language, recording.spoken_language, recording.translations],
  );

  /**
   * Show the reading in this person's language, not the one it was read in.
   *
   * The transcript stays in the words that were spoken — that is what a
   * transcript is for, and a translated one is a different document. The
   * *reading* is different: the summary, the key points and the action items
   * are Tok-Tok explaining the meeting, and an explanation belongs in the
   * language the person chose to read the app in.
   *
   * This is for recordings made before that was true. A new one is already
   * read in their language, because the picker defaults to it now. An old one
   * was read in English for everybody, so without this a Telugu speaker opens
   * their own archive and finds all of it in English with no sign that
   * anything else is available.
   *
   * Deliberately after the first render rather than as the initial state. The
   * original always exists and needs no fetching, so the screen draws at once
   * and the words are replaced when the translation lands — rather than
   * claiming Telugu is selected while showing English, or showing nothing
   * while a model is called.
   *
   * Runs once per recording. `chooseLanguage` is a no-op when the translation
   * is already on the row, and the row is the cache, so reopening is free.
   */
  const followedProfile = useRef(false);
  useEffect(() => {
    if (followedProfile.current) return;
    const mine = normaliseLanguage(user?.default_recording_language ?? user?.preferred_language);
    if (
      sameLanguage(mine, recording.language) &&
      (!recording.spoken_language || sameLanguage(recording.spoken_language, mine))
    ) {
      return;
    }
    followedProfile.current = true;
    void chooseLanguage(mine);
  }, [chooseLanguage, recording.language, recording.spoken_language, user]);

  /**
   * Read it aloud, using the voices the browser already has.
   *
   * No server and no vendor: `speechSynthesis` ships with the browser. The
   * cost is that which languages exist is the device's business — Hindi is
   * usually there, Telugu often is not, and a desktop browser carries fewer
   * voices than a phone. So this looks for a matching voice and says plainly
   * when there is not one, rather than reading Telugu text aloud in an
   * English voice, which is worse than silence.
   */
  const speak = useCallback(() => {
    if (typeof window === 'undefined' || !window.speechSynthesis) return;
    if (speaking) {
      window.speechSynthesis.cancel();
      setSpeaking(false);
      return;
    }

    const text = [reading.summary, ...reading.key_points].filter(Boolean).join('. ');
    if (!text) return;

    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = shown;
    // Match on the base language: a device with "hi-IN" and one with plain
    // "hi" should both count as having Hindi.
    const base = shown.split('-')[0];
    const voice = window.speechSynthesis
      .getVoices()
      .find((v) => v.lang === shown) ??
      window.speechSynthesis.getVoices().find((v) => v.lang.split('-')[0] === base);
    if (voice) utterance.voice = voice;

    utterance.onend = () => setSpeaking(false);
    utterance.onerror = () => setSpeaking(false);
    setSpeaking(true);
    window.speechSynthesis.speak(utterance);
  }, [reading, shown, speaking]);

  /** Whether this browser has any voice for the chosen language. */
  const hasVoice = useMemo(() => {
    if (typeof window === 'undefined' || !window.speechSynthesis) return false;
    const base = shown.split('-')[0];
    return window.speechSynthesis.getVoices().some((v) => v.lang.split('-')[0] === base);
  }, [shown]);

  /**
   * Make the browser work out how long a browser-recorded file is.
   *
   * `MediaRecorder` writes a WebM meant for streaming: the Segment is marked
   * unknown-size and no Duration is written, because at the moment it starts
   * writing it genuinely does not know how long the recording will be. The
   * file is completely valid and every byte plays — it simply never says how
   * many bytes there are.
   *
   * `<audio>` believes the container, so it reports a duration of `Infinity`,
   * renders 0:00 / 0:00, and refuses to seek. The recording looks broken and
   * is not.
   *
   * Seeking far past the end forces the browser to scan to the real end and
   * replace `Infinity` with the true length; it then fires `durationchange`
   * and we put the playhead back. It is a known trick rather than an elegant
   * one, and the alternative is rewriting the container server-side on every
   * upload to fix a number we already know.
   */
  const teachItTheLength = useCallback(() => {
    const element = player.current;
    if (!element || Number.isFinite(element.duration)) return;

    const settle = () => {
      if (!Number.isFinite(element.duration)) return;
      element.removeEventListener('durationchange', settle);
      // Back to the start, without the seek counting as the person scrubbing.
      element.currentTime = 0;
    };
    element.addEventListener('durationchange', settle);
    element.currentTime = 1e101;
  }, []);

  const [renaming, setRenaming] = useState(false);
  const [title, setTitle] = useState(recording.title);

  useEffect(() => {
    void flow.playbackUrl(recording.id).then(setAudio);
  }, [flow, recording.id]);

  // A recording opened while still being read should finish in front of
  // the person watching it, rather than needing them to go back and return.
  useEffect(() => {
    if (recording.status !== 'transcribing') return;
    const timer = setInterval(() => void onReload(recording.id), 4000);
    return () => clearInterval(timer);
  }, [recording.id, recording.status, onReload]);

  return (
    <SectionPage title={recording.title}>
      <button type="button" onClick={onBack} className="-mt-4 self-start text-sm text-accent hover:underline">
        ‹ All recordings
      </button>

      <div className="flex flex-wrap items-center gap-3">
        {renaming ? (
          <>
            <input
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              className="rounded-lg border border-rule bg-surface px-3 py-1.5 text-sm text-ink"
            />
            <Button
              onClick={() => {
                void flow.rename(recording.id, title.trim() || recording.title);
                setRenaming(false);
              }}
            >
              Save
            </Button>
          </>
        ) : (
          <button
            type="button"
            onClick={() => setRenaming(true)}
            className="text-xs text-ink-soft hover:text-ink"
          >
            Rename
          </button>
        )}
        <button
          type="button"
          onClick={() => {
            void flow.remove(recording.id);
            onBack();
          }}
          className="text-xs text-ink-soft hover:text-danger"
        >
          Delete
        </button>
      </div>

      {audio && (
        // Native controls rather than a bespoke player: scrubbing, speed and
        // keyboard access all come free and all work better than a first
        // attempt at rebuilding them.
        //
        // `preload="metadata"`, not "none": with "none" the element knows
        // nothing until somebody presses play, so it renders 0:00 / 0:00 over
        // a full-width progress bar and reads as a broken recording before
        // anybody has touched it.
        <audio
          ref={player}
          src={audio}
          controls
          className="w-full"
          preload="metadata"
          onLoadedMetadata={teachItTheLength}
        />
      )}
      {/* The length we measured when it was recorded, which is the one number
          here that is always right. The element's own clock is unreliable on
          a browser-recorded file — see `teachItTheLength`. */}
      {recording.duration_ms ? (
        <p className="text-xs text-ink-soft">{formatDuration(recording.duration_ms)} long</p>
      ) : null}

      {recording.status === 'transcribing' && (
        <p className="rounded-lg bg-accent-wash px-4 py-3 text-sm text-accent">
          Being read. A long meeting takes a minute or two — this updates on its own.
        </p>
      )}
      {/* Failed, or never registered. Both mean audio sitting in storage
          that nothing is going to read, and both are answered by the same
          button — the server decides which by asking storage. */}
      {(recording.status === 'failed' || recording.status === 'pending') && (
        <div className="flex flex-wrap items-center gap-3 rounded-lg bg-danger-wash px-4 py-3">
          <p className="flex-1 text-sm text-danger">
            {recording.status === 'pending'
              ? 'This never finished being sent for reading. The audio is here.'
              : (recording.error ?? 'That recording could not be read.')}
          </p>
          <button
            type="button"
            disabled={retrying}
            onClick={() => {
              setRetrying(true);
              void flow.retry(recording.id).then((ok) => {
                setRetrying(false);
                if (ok) void onReload(recording.id);
              });
            }}
            className="rounded-md border border-danger px-3 py-1.5 text-sm text-danger disabled:opacity-50"
          >
            {retrying ? 'Trying…' : 'Try again'}
          </button>
        </div>
      )}

      {/* Language, and reading it aloud. Placed above the written half
          because it changes everything below it. */}
      {recording.status === 'ready' && recording.summary && (
        <section className="flex flex-wrap items-center gap-2">
          {LANGUAGES.map((option) => (
            <button
              key={option.code}
              type="button"
              onClick={() => void chooseLanguage(option.code)}
              disabled={translating}
              className={`rounded-full border px-3 py-1 text-sm disabled:opacity-50 ${
                shown === option.code
                  ? 'border-accent bg-accent-wash text-accent'
                  : 'border-rule text-ink-soft hover:text-ink'
              }`}
            >
              {option.label}
            </button>
          ))}
          <button
            type="button"
            onClick={speak}
            disabled={translating || !hasVoice}
            title={hasVoice ? undefined : 'This browser has no voice for that language'}
            className="rounded-full border border-rule px-3 py-1 text-sm text-ink-soft hover:text-ink disabled:opacity-50"
          >
            {speaking ? 'Stop' : 'Read aloud'}
          </button>
          {translating && <span className="text-xs text-ink-soft">Translating…</span>}
          {/* Said rather than left as a dead button somebody keeps pressing.
              Whether a voice exists is the device's business, not ours. */}
          {!hasVoice && !translating && (
            <span className="text-xs text-ink-soft">
              No {LANGUAGES.find((l) => l.code === shown)?.label} voice on this device.
            </span>
          )}
        </section>
      )}

      {reading.summary && (
        <section className="flex flex-col gap-2">
          <h2 className="text-sm font-semibold text-ink">Summary</h2>
          <p className="text-sm text-ink-mid">{reading.summary}</p>
        </section>
      )}

      {!!reading.key_points.length && (
        <section className="flex flex-col gap-2">
          <h2 className="text-sm font-semibold text-ink">Important points</h2>
          <ul className="flex list-disc flex-col gap-1 pl-5 text-sm text-ink-mid">
            {reading.key_points.map((point, index) => (
              <li key={index}>{point}</li>
            ))}
          </ul>
        </section>
      )}

      {!!reading.action_items.length && (
        <section className="flex flex-col gap-2">
          <h2 className="text-sm font-semibold text-ink">Action items</h2>
          <ul className="flex flex-col gap-2">
            {reading.action_items.map((item, index) => (
              <li key={index} className="rounded-lg border border-rule bg-surface p-3">
                <p className="text-sm text-ink">{item.what}</p>
                <p className="mt-0.5 text-xs text-ink-soft">
                  {/* Said rather than guessed. A name or date nobody
                      mentioned is worse than an honest blank. */}
                  {[item.who ?? 'Nobody named', item.due ?? 'No deadline said'].join(' · ')}
                </p>
              </li>
            ))}
          </ul>
        </section>
      )}

      <Roster recordingId={recording.id} />

      {!!segments.length && (
        <section className="flex flex-col gap-2">
          <div className="flex items-baseline gap-3">
            <h2 className="text-sm font-semibold text-ink">Transcript</h2>
            {/* The words as they were spoken, one click away — offered only
                when what is on screen is a translation of them. */}
            {transcriptIsTranslated && (
              <button
                type="button"
                onClick={() => setSpokenTranscript((value) => !value)}
                className="text-xs text-[var(--ink-soft)] underline-offset-2 hover:underline"
              >
                {spokenTranscript
                  ? `Show in ${languageLabel(shown)}`
                  : `Show what was said${
                      recording.spoken_language
                        ? ` in ${languageLabel(recording.spoken_language)}`
                        : ''
                    }`}
              </button>
            )}
          </div>
          <div className="flex flex-col gap-2">
            {segments.map((segment, index) => (
              <p key={index} className="flex gap-3 text-sm">
                <span className="w-24 shrink-0 text-xs tabular-nums text-ink-soft">
                  {[segment.start, segment.speaker].filter(Boolean).join(' ')}
                </span>
                <span className="text-ink-mid">{segment.text}</span>
              </p>
            ))}
          </div>
        </section>
      )}
    </SectionPage>
  );
}

/**
 * Who this meeting committed to what.
 *
 * Deliberately not the `action_items` above, which are the words of the
 * summary. These are the tracked obligations the same meeting produced: each
 * has an owner, a state and a deadline, and each moves independently — one
 * meeting naming three people for three things is three separate things to
 * chase, which a list of strings cannot be.
 *
 * Rendered only for accounts on the obligation rollout, and only when the
 * reading actually produced some. A heading over an empty list would suggest
 * the extraction failed, when most meetings simply commit nobody to
 * anything.
 */
function Roster({ recordingId }: { recordingId: string }) {
  const enabled = useObligationsUi();
  const [items, setItems] = useState<
    components['schemas']['ObligationOut'][]
  >([]);

  useEffect(() => {
    if (!enabled) return;
    let alive = true;
    void (async () => {
      const { data } = await api.GET('/v1/recordings/{recording_id}/obligations', {
        params: { path: { recording_id: recordingId } },
      });
      if (alive) setItems(data?.obligations ?? []);
    })();
    return () => {
      alive = false;
    };
  }, [enabled, recordingId]);

  if (!enabled || items.length === 0) return null;

  return (
    <section className="flex flex-col gap-2">
      <h2 className="text-sm font-semibold text-ink">Being tracked</h2>
      <ul className="flex flex-col gap-2">
        {items.map((item) => (
          <li key={item.id} className="rounded-lg border border-rule bg-surface p-3">
            <p className="text-sm text-ink">{item.task}</p>
            <p className="mt-0.5 text-xs text-ink-soft">
              {[
                item.owner_name ?? 'Nobody named',
                item.state_label,
                item.deadline_text ?? 'No deadline said',
              ].join(' · ')}
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
}
