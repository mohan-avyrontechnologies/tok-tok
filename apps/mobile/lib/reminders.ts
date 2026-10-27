/**
 * Reminders, from the phone's side.
 *
 * The mirror of `lib/voice.ts`, and built on the same principle: every
 * decision — what was said, what it means in English, when it resolves to,
 * which existing reminder a phrase refers to — is made by the backend, by the
 * same endpoints the web app calls. This file records audio, posts it, and
 * relays the answers. There is no second reminder implementation here and no
 * date parsing in React Native.
 *
 * What comes back is always English. `/v1/ai/transcribe` has no field for the
 * speaker's own words and neither does a reminder, so there is nothing for
 * this layer to leak.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AudioModule,
  RecordingPresets,
  useAudioRecorder,
  type AudioRecorder,
} from 'expo-audio';

import { microphoneMessage } from './microphone';
import { askForMicrophone } from './microphone-prompt';
import { File } from 'expo-file-system';

import type { components } from '@toktok/api-client';

import * as alarms from './alarms';

import { SAVE_TIMEOUT_MS, timedOut, timeoutSignal } from '@toktok/contracts';

import { api, errorMessage } from './api';
import { holdMicrophone, releaseMicrophone } from './audio';

export type Reminder = components['schemas']['ReminderOut'];
export type ReminderPreview = components['schemas']['ReminderPreview'];

/**
 * Where the flow is. Named stages rather than a pile of booleans, because
 * hearing, understanding and saving fail differently and the sheet has to be
 * able to say which one is happening.
 */
export type ReminderStage =
  | 'idle'
  | 'recording'
  | 'transcribing'
  | 'parsing'
  | 'confirming'
  | 'choosing'
  | 'saving';

/** Android records AAC in an MPEG-4 container; the API allows this type. */
const RECORDING_MIME = 'audio/mp4';

/**
 * What `due_at` says for a reminder that fires at a place.
 *
 * Far enough ahead that no list, bucket or sort treats it as imminent, and
 * nothing fires on it: a place reminder is fired by Android's geofencing from
 * the fence list, and the time sweep looks at a different column. The same
 * placeholder the server uses — see `NO_DEADLINE` in
 * `modules/reminders/as_obligations.py` — and the same one the reminders
 * table used for its own place reminders before they moved.
 *
 * It exists because `due_at` is not optional on the wire and cannot become
 * optional without breaking every build that has been sending it.
 */
const NO_DEADLINE = '2099-12-31T00:00:00Z';

/** The phone's own zone. The server must not guess this. */
function deviceZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Kolkata';
  } catch {
    return 'Asia/Kolkata';
  }
}

export interface ReminderFlow {
  stage: ReminderStage;
  error: string | null;
  /** Not an error — something we need to know before acting. */
  question: string | null;
  level: number;
  elapsedMs: number;

  text: string;
  setText: (value: string) => void;

  preview: ReminderPreview | null;
  /** Editable on the confirmation card: a misheard word must be fixable. */
  title: string;
  setTitle: (value: string) => void;

  /** Rang on an earlier day and never acknowledged. Still live, still
   *  actionable — kept apart so it stops being presented as due today. */
  overdue: Reminder[];
  today: Reminder[];
  upcoming: Reminder[];
  /** Every reminder, finished ones included. The categories filter this. */
  all: Reminder[];
  loading: boolean;

  startRecording: () => Promise<void>;
  cancelRecording: () => void;
  finishRecording: () => Promise<void>;
  understand: (phrase?: string) => Promise<void>;
  /**
   * Save the previewed reminder.
   *
   * `placeId` for one that fires at a place, once the person has chosen
   * which place the words meant. Absent for a timed one.
   */
  confirm: (placeId?: string) => Promise<void>;
  dismissPreview: () => void;
  pick: (reminderId: string) => Promise<void>;
  act: (
    reminderId: string,
    action: 'complete' | 'snooze' | 'cancel' | 'pause' | 'resume',
  ) => Promise<void>;
  refresh: () => Promise<void>;
}

export function useReminders(): ReminderFlow {
  const recorder: AudioRecorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);
  const zone = deviceZone();

  const [stage, setStage] = useState<ReminderStage>('idle');
  const [error, setError] = useState<string | null>(null);
  const [question, setQuestion] = useState<string | null>(null);
  const [level, setLevel] = useState(0);
  const [elapsedMs, setElapsedMs] = useState(0);

  const [text, setText] = useState('');
  const [preview, setPreview] = useState<ReminderPreview | null>(null);
  const [title, setTitle] = useState('');

  const [all, setAll] = useState<Reminder[]>([]);
  const [overdue, setOverdue] = useState<Reminder[]>([]);
  const [today, setToday] = useState<Reminder[]>([]);
  const [upcoming, setUpcoming] = useState<Reminder[]>([]);
  const [loading, setLoading] = useState(true);

  const ticker = useRef<ReturnType<typeof setInterval> | null>(null);

  const stopTicker = useCallback(() => {
    if (ticker.current) clearInterval(ticker.current);
    ticker.current = null;
  }, []);

  // Only our own timer. The recorder is deliberately *not* touched here.
  //
  // `useAudioRecorder` builds it with `useReleasingSharedObject`, which
  // releases the native object in its own unmount effect — and that hook is
  // called above this one, so React runs its cleanup first. Reading
  // `recorder.isRecording` afterwards touches a freed handle and throws
  // "Cannot use shared object that was already released", which surfaces as
  // a render error while the screen is being torn down.
  //
  // The microphone still gets freed: releasing the recorder stops it. Doing
  // it ourselves was never necessary, only a race we lose.
  useEffect(() => stopTicker, [stopTicker]);

  // --- the list ------------------------------------------------------------
  const refresh = useCallback(async () => {
    try {
      const result = await api.GET('/v1/reminders', {
        // `include_done` so Completed is a filter over what is already here
        // rather than a second request every time somebody taps the chip.
        // The archive is small — these are one person's own reminders.
        params: { query: { timezone: zone, include_done: true } },
      });
      if (result.error || !result.data) {
        setError('Could not load your reminders.');
        setLoading(false);
        return;
      }
      const overdue = (result.data.overdue ?? []) as Reminder[];
      const today = result.data.today as Reminder[];
      const upcoming = result.data.upcoming as Reminder[];
      setOverdue(overdue);
      setToday(today);
      setUpcoming(upcoming);
      // Everything, including what is finished and cancelled. The three
      // buckets above are live-only and decided by the server, because
      // "today" depends on a timezone; the rest are derived from this.
      setAll(result.data.reminders as Reminder[]);

      // Make the phone's alarms match what the server just said. Done here,
      // on every load, rather than at each place a reminder changes: one of
      // those would eventually be forgotten, and the list is refreshed after
      // all of them anyway. It also repairs alarms lost to a reinstall or to
      // a reminder created on another device.
      // Overdue is deliberately not synced. Those times are already past,
      // so scheduling an alarm for one would either fire immediately or be
      // rejected outright — the reminder already rang once, on the day it
      // was due.
      void alarms.sync([...today, ...upcoming]);
    } catch {
      setError('Could not reach Tok-Tok. Check your connection.');
    }
    setLoading(false);
  }, [zone]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // --- understanding -------------------------------------------------------
  const applyTo = useCallback(
    async (result: ReminderPreview, reminderId: string) => {
      setStage('saving');
      setError(null);
      const target = { params: { path: { reminder_id: reminderId } } };

      try {
        if (result.action === 'cancel') {
          await api.DELETE('/v1/reminders/{reminder_id}', target);
        } else if (result.action === 'complete') {
          await api.POST('/v1/reminders/{reminder_id}/complete', target);
        } else if (result.action === 'pause') {
          await api.POST('/v1/reminders/{reminder_id}/pause', target);
        } else if (result.action === 'resume') {
          await api.POST('/v1/reminders/{reminder_id}/resume', target);
        } else if (result.action === 'snooze') {
          await api.POST('/v1/reminders/{reminder_id}/snooze', {
            ...target,
            body: { minutes: result.snooze_minutes ?? 10 },
          });
        } else if (result.action === 'reschedule' && result.due_at) {
          await api.PATCH('/v1/reminders/{reminder_id}', {
            ...target,
            // Moving a repeating reminder keeps the repeat; dropping it is a
            // separate request the user has to actually make.
            body: { due_at: result.due_at, timezone: zone, clear_recurrence: false },
          });
        }
      } catch {
        setStage('idle');
        setError('Could not reach Tok-Tok. Check your connection.');
        return;
      }

      setStage('idle');
      setText('');
      setPreview(null);
      await refresh();
    },
    [zone, refresh],
  );

  const understand = useCallback(
    async (phrase?: string, language?: string | null) => {
      const said = (phrase ?? text).trim();
      if (!said) return;

      setStage('parsing');
      setError(null);
      setQuestion(null);

      let result: ReminderPreview;
      try {
        const response = await api.POST('/v1/reminders/parse', {
          body: {
            text: said,
            timezone: zone,
            language: language ?? null,
            source: language ? 'voice' : 'text',
          },
        });
        if (response.error || !response.data) {
          setStage('idle');
          setError(errorMessage(response.error, 'Could not work out what to remind you about.'));
          return;
        }
        result = response.data as ReminderPreview;
      } catch {
        setStage('idle');
        setError('Could not reach Tok-Tok. Check your connection.');
        return;
      }

      setPreview(result);
      setTitle(result.title);

      if (result.needs_clarification) {
        // A question, not a failure. The text stays put so the missing half
        // can be added rather than the whole thing retyped.
        setStage('idle');
        setQuestion(result.question);
        return;
      }

      if (result.action === 'list_today' || result.action === 'list_upcoming') {
        setStage('idle');
        setText('');
        await refresh();
        return;
      }

      if (result.action === 'unknown') {
        setStage('idle');
        setQuestion('That did not sound like a reminder. Try "remind me tomorrow at 10 AM to…".');
        return;
      }

      if (result.action === 'create_task') {
        // No time and no place, which is a whole request rather than half
        // of one.
        //
        // Written straight down, with no card. "Call the bank" used to come
        // back as "When should I remind you about …?" — the product asking
        // for something the person did not have, about a task it had
        // understood perfectly. A confirmation card would be the same
        // question with a button on it.
        //
        // It is not silent: an open task starts asking after the delay on
        // the account and then keeps asking until it is done. And it is on
        // the list immediately, with Change place and Delete on the row, so
        // the ways to adjust it are where every other task's are.
        await writeDown(result.title || said);
        return;
      }

      if (result.action === 'create') {
        setStage('confirming');
        return;
      }

      if (result.matches.length === 0) {
        setStage('idle');
        setQuestion('No reminder matches that.');
        return;
      }
      if (result.matches.length > 1) {
        // Refused on purpose: picking the closest would silently change one
        // of several reminders the phrase could have meant.
        setStage('choosing');
        return;
      }
      await applyTo(result, result.matches[0]!.id);
    },
    [text, zone, refresh, applyTo],
  );

  /**
   * A task with no time and no place, written down as itself.
   *
   * Posts to the obligations API rather than to reminders, which is the
   * whole point of the split: a reminder is a row built around a moment —
   * `due_at` is not nullable and the label is derived from it — and bending
   * that shape to hold a timeless row would change the facade every existing
   * client reads. An open task is an obligation, which is where open tasks
   * already live and already get the delay-then-chase behaviour.
   */
  const writeDown = useCallback(
    async (task: string): Promise<void> => {
      try {
        const { error: refused } = await api.POST('/v1/obligations', {
          body: { task },
        });
        if (refused) {
          setStage('idle');
          setError(errorMessage(refused, 'That task could not be saved.'));
          return;
        }
      } catch {
        setStage('idle');
        setError('Could not reach Tok-Tok. Check your connection.');
        return;
      }
      // Cleared, because it worked. The box keeping its text after a
      // successful save is how somebody ends up with the same task twice.
      setText('');
      setPreview(null);
      setStage('idle');
      await refresh();
    },
    [refresh],
  );

  // --- speaking ------------------------------------------------------------
  const startRecording = useCallback(async () => {
    setError(null);
    setQuestion(null);

    // Three outcomes, not two. "Never again" and "this build cannot ask"
    // are indistinguishable from the response alone — both come back
    // refusing — and only one of them has anything in Settings to change.
    const mic = await askForMicrophone();
    if (!mic.ok) {
      setError(microphoneMessage(mic.reason, 'set a reminder by voice'));
      return;
    }

    try {
      // Without this Android records through the media route, which on many
      // devices yields a near-silent file that transcribes to nothing.
      await holdMicrophone();
      await recorder.prepareToRecordAsync();
      recorder.record();
    } catch {
      // Released on the way out: the mode may already have been set before
      // whatever failed, and a session held after a failed start is a
      // microphone reserved from every other app until the process dies.
      await releaseMicrophone();
      setError('Could not start recording. Try again.');
      return;
    }

    setElapsedMs(0);
    setStage('recording');

    const startedAt = Date.now();
    stopTicker();
    ticker.current = setInterval(() => {
      setElapsedMs(Date.now() - startedAt);
      const status = recorder.getStatus();
      const db = typeof status.metering === 'number' ? status.metering : -160;
      setLevel(Math.max(0, Math.min(1, (db + 60) / 60)));
    }, 100);
  }, [recorder, stopTicker]);

  const cancelRecording = useCallback(() => {
    stopTicker();
    setLevel(0);
    if (recorder.isRecording) void recorder.stop();
    // Stopping the recorder does not hand the microphone back; only this
    // does. Without it Android keeps showing its recording indicator, and
    // the person who just tapped Cancel has every reason to believe it did
    // nothing.
    void releaseMicrophone();
    setStage('idle');
  }, [recorder, stopTicker]);

  const finishRecording = useCallback(async () => {
    stopTicker();
    setLevel(0);
    setStage('transcribing');

    let uri: string | null = null;
    try {
      await recorder.stop();
      uri = recorder.uri;
    } catch {
      setStage('idle');
      setError('That recording could not be saved.');
      return;
    } finally {
      // `finally`, so the microphone comes back whether the stop succeeded
      // or threw. This is the one that matters: it is the path Done takes,
      // and leaving the session open here is what made a stopped recording
      // look like one that would not stop.
      await releaseMicrophone();
    }
    if (!uri) {
      setStage('idle');
      setError('That recording could not be saved.');
      return;
    }

    // Expo's fetch builds the multipart body itself, and its converter
    // accepts only three shapes: a string, a Blob, or an object exposing
    // `bytes()`. React Native's classic `{ uri, name, type }` file
    // descriptor — which RN's own XMLHttpRequest does understand — is none
    // of those, so it threw "Unsupported FormDataPart implementation" and
    // every recording failed before it left the device.
    //
    // `name` and `type` are stated rather than inferred from the path, and
    // both are load-bearing: the filename is what makes python-multipart
    // treat this as a file part (without one FastAPI sees a plain string
    // field), and the content type has to be a value the server's audio
    // allowlist actually contains — it has `audio/mp4`, not `audio/m4a`,
    // which is what the extension alone would have produced.
    const recording = new File(uri);
    const form = new FormData();
    form.append('audio', {
      name: 'utterance.m4a',
      type: RECORDING_MIME,
      // Read lazily, only when the body is serialised.
      bytes: () => recording.bytes(),
    } as unknown as Blob);

    try {
      // The same endpoint voice routing uses, unchanged. English comes back
      // whatever was spoken.
      const result = await api.POST('/v1/ai/transcribe', {
        body: {} as never,
        bodySerializer: () => form,
      });
      if (result.error || !result.data) {
        setStage('idle');
        setError(errorMessage(result.error, 'Those words could not be made out.'));
        return;
      }
      if (result.data.stub) {
        setStage('idle');
        setError('Speech recognition is not set up yet, so this cannot be set by voice.');
        return;
      }
      const english = result.data.text.trim();
      if (!english) {
        setStage('idle');
        setError('That did not catch anything. Try again, a little closer.');
        return;
      }
      setText(english);
      await understand(english, result.data.language);
    } catch {
      setStage('idle');
      setError('Could not reach Tok-Tok. Check your connection.');
    }
  }, [recorder, stopTicker, understand]);

  // --- saving --------------------------------------------------------------
  /**
   * Save it, optionally at a place the person has just chosen.
   *
   * `placeId` arrives from `NameThePlace` once they have said which Aminpur
   * they meant. Until item 3 of this round a reminder could only have a
   * time, and the first line of this function said so — `!preview?.due_at`
   * returned, so a sentence that named a doorway instead of a clock could
   * not be saved at all even once the place had been resolved.
   */
  const confirm = useCallback(async (placeId?: string) => {
    if (!preview) return;
    // One of the two, and a place counts. A reminder with neither has
    // nothing to fire on, and that is what `needs_clarification` is for.
    if (!preview.due_at && !placeId) return;
    const cleaned = title.trim();
    if (!cleaned) return;

    setStage('saving');
    setError(null);

    // Set the alarm before asking the server, not after.
    //
    // This phone can ring on its own; the server call is what makes the
    // reminder exist on every *other* device. Doing them in this order is
    // what makes a lost request cost a row rather than a reminder. Less
    // common now that the API no longer sleeps — a warm request answers in
    // about 100ms — but a phone on a train still loses requests, and the
    // ordering costs nothing when nothing goes wrong.
    // Only for a reminder with a time. A place reminder is fired by
    // Android's geofencing, which this phone registers from the fence list —
    // there is no instant to ring at, and scheduling one for the far-future
    // placeholder would be an alarm set for the year 2099.
    const localAlarm = preview.due_at
      ? await alarms.scheduleLocally(cleaned, preview.due_at)
      : null;

    // Bounded, where nothing in this app was before. Ninety seconds was
    // chosen against a 72-second cold start that no longer happens; it
    // stays because what it exists to stop is a request that has died
    // leaving the screen on "saving" for ever, and that is unchanged.
    const deadline = timeoutSignal(SAVE_TIMEOUT_MS);

    try {
      const result = await api.POST('/v1/reminders', {
        signal: deadline.signal,
        body: {
          title: cleaned,
          // The placeholder is what this surface has always used for a
          // reminder with no clock: `due_at` is not optional on the wire and
          // cannot become optional without breaking every client that has
          // been sending it since the first build.
          due_at: preview.due_at ?? NO_DEADLINE,
          place_id: placeId ?? null,
          // Arriving, not leaving. "Near Aminpur" is somewhere to be when
          // reminded; "when I leave" is a different sentence and is not one
          // the parser reads yet.
          trigger: placeId ? ('arrive' as const) : null,
          // What was said about a journey, kept so the task still shows what
          // was asked for. No trigger can express it — see the preview.
          heading_to: preview.heading_to || null,
          timezone: preview.timezone,
          // Everything this screen creates is somebody reminding themselves
          // of something. The other seven types are set by the engine that
          // derives them from messages, which does not exist yet.
          type: 'personal',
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
          source: 'voice',
          source_transcript: text || null,
        },
      });
      if (result.error) {
        // The server answered and said no, so the local alarm would be
        // ringing for something that does not exist.
        await alarms.forgetLocal(localAlarm);
        setStage('confirming');
        setError(errorMessage(result.error, 'That reminder could not be set.'));
        return;
      }
      // Confirmed. `sync` owns the alarm from here, and two alarms for one
      // reminder is two notifications.
      await alarms.forgetLocal(localAlarm);
    } catch (failure) {
      // Deliberately *not* cancelled here. Nobody knows whether the write
      // landed — a timeout is silence, not a refusal — and a reminder that
      // rings on this phone while the server never heard of it is far
      // better than one that rings nowhere.
      setStage('confirming');
      setError(
        localAlarm
          ? timedOut(failure)
            ? 'Tok-Tok is slow to answer. This phone will still remind you, but it may not appear on your other devices.'
            : 'Could not reach Tok-Tok. This phone will still remind you, but it may not appear on your other devices.'
          : 'Could not reach Tok-Tok. Check your connection.',
      );
      return;
    } finally {
      deadline.cancel();
    }

    setStage('idle');
    setPreview(null);
    setText('');
    await refresh();
  }, [preview, title, text, refresh]);

  const dismissPreview = useCallback(() => {
    setPreview(null);
    setStage('idle');
  }, []);

  const pick = useCallback(
    async (reminderId: string) => {
      if (!preview) return;
      await applyTo(preview, reminderId);
    },
    [preview, applyTo],
  );

  const act = useCallback(
    async (
      reminderId: string,
      action: 'complete' | 'snooze' | 'cancel' | 'pause' | 'resume',
    ) => {
      setError(null);
      const target = { params: { path: { reminder_id: reminderId } } };
      try {
        if (action === 'cancel') {
          await api.DELETE('/v1/reminders/{reminder_id}', target);
        } else if (action === 'complete') {
          await api.POST('/v1/reminders/{reminder_id}/complete', target);
        } else if (action === 'pause') {
          await api.POST('/v1/reminders/{reminder_id}/pause', target);
        } else if (action === 'resume') {
          await api.POST('/v1/reminders/{reminder_id}/resume', target);
        } else {
          await api.POST('/v1/reminders/{reminder_id}/snooze', {
            ...target,
            body: { minutes: 10 },
          });
        }
      } catch {
        setError('Could not reach Tok-Tok. Check your connection.');
        return;
      }
      await refresh();
    },
    [refresh],
  );

  return {
    stage,
    error,
    question,
    level,
    elapsedMs,
    text,
    setText,
    preview,
    title,
    setTitle,
    overdue,
    today,
    upcoming,
    all,
    loading,
    startRecording,
    cancelRecording,
    finishRecording,
    understand,
    confirm,
    dismissPreview,
    pick,
    act,
    refresh,
  };
}
