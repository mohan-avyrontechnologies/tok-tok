/**
 * Recording a meeting, on a phone.
 *
 * Three steps that have to all happen or none of them usefully do: ask the
 * server for somewhere to put the audio, put it there, then tell the server
 * it landed. The middle step goes straight to object storage and never
 * through the API, so an hour of audio does not occupy a worker.
 *
 * After that the work is somebody else's — a queued job transcribes and
 * summarises — so this polls. Polling rather than a socket because it runs
 * for a minute or two at most, ends on its own, and a socket event would be
 * a new contract for one screen.
 *
 * The recorder is driven exactly as `voice.ts` drives it, including the
 * things that module learned the hard way: hold the microphone before
 * preparing, release it on every path out, and never touch the recorder in
 * an unmount cleanup — `useAudioRecorder` frees the native object in its
 * own effect, which React runs first.
 *
 * One thing it does that `voice.ts` does not: ask for the microphone *in the
 * background*. A meeting is recorded by putting the phone down, and a phone
 * put down locks its screen — at which point Android stops giving audio to an
 * app that is merely running and gives it only to one running a foreground
 * service. `expo-audio` has that service; it is off unless asked for, and
 * asking for it needs notification permission, so the asking happens in
 * `recording-session.ts` before the recorder is touched.
 *
 * The same sleep is why the duration is subtracted from two instants rather
 * than counted by the ticker below. See `recording-session.ts`.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { Platform } from 'react-native';
import { File } from 'expo-file-system';
import {
  RecordingPresets,
  useAudioRecorder,
  useAudioRecorderState,
  type AudioRecorder,
} from 'expo-audio';

import { api, errorMessage, UNREACHABLE } from './api';
import type { MovedTask, Speaker } from './speakers';
// Re-exported, because a recording is where a caller meets these: a screen
// already imports `Recording` from here and should not have to know which
// file the names live in.
export { canonicalLabel, speakerName, speakersIn } from './speakers';
export type { MovedTask, Speaker } from './speakers';
import * as callCapture from 'call-capture';
import { canRecordWhileHidden, holdMicrophone, releaseMicrophone } from './audio';
import { microphoneMessage } from './microphone';
import { askForMicrophone } from './microphone-prompt';
import {
  elapsedMs as elapsedFrom,
  LOST_MICROPHONE,
  NO_SILENCE,
  observeLevel,
  planBackgroundRecording,
  type SilenceWatch,
} from './recording-session';

export interface ActionItem {
  what: string;
  who: string | null;
  due: string | null;
}

export interface Segment {
  start: string;
  speaker: string;
  text: string;
}


/** The parts of a recording that can be translated. */
export interface Reading {
  summary: string;
  key_points: string[];
  action_items: ActionItem[];
  // The transcript, turn by turn. Optional because a translation can be
  // made without it — an hour of talking does not always fit through a
  // model, and losing the summary over that would be the wrong trade. Absent
  // means "show the words that were spoken".
  segments?: Segment[];
  /**
   * The titles of the tasks this recording created, by obligation id.
   *
   * Keyed by id rather than positional: the roster and the action items are
   * two different lists, and a task can be dismissed or deleted between the
   * two being read. Absent means the roster shows what its rows hold.
   */
  tasks?: Record<string, string>;
}

export interface Recording {
  id: string;
  kind: 'meeting' | 'call';
  title: string;
  status: 'pending' | 'transcribing' | 'ready' | 'failed';
  error: string | null;
  /** What the summary is written in: the chip the person picked. */
  language: string;
  /**
   * What was actually spoken, when it is known.
   *
   * Not the same question as `language`, which is why both exist. Somebody
   * can hold a Telugu conversation with the English chip selected, and the
   * screen then has an English summary over a Telugu transcript — so the
   * transcript needs translating even though the summary does not.
   *
   * Null for recordings read before the question was asked, and null means
   * *unknown*, not "same as `language`". Reading it as "same" is the bug.
   */
  spoken_language?: string | null;
  duration_ms: number | null;
  size_bytes: number | null;
  created_at: string;
  transcript?: string | null;
  summary?: string | null;
  segments?: Segment[];
  key_points?: string[];
  action_items?: ActionItem[];
  /**
   * The same reading in other languages, keyed by BCP-47 tag. A language that
   * has never been asked for is simply absent.
   */
  translations?: Record<string, Reading>;
  /**
   * Who each voice belongs to, keyed by the label the transcript used.
   *
   * Empty until somebody says. That is not the same claim as "the labels are
   * right", and the screen shows different things for the two.
   */
  speakers?: Record<string, Speaker>;
}

export type Stage = 'idle' | 'recording' | 'saving';

const POLL_MS = 4000;
const POLL_LIMIT = 150;

/** Phones record m4a; the server's allowlist names it by its real type. */
const RECORDING_MIME = 'audio/mp4';

export function useRecordings() {
  // Metering is not on in the preset and is the only way to notice the
  // microphone going silent — Android hands the loser of a capture contest
  // silence rather than an error, so the signal is the only witness.
  const recorder: AudioRecorder = useAudioRecorder({
    ...RecordingPresets.HIGH_QUALITY,
    isMeteringEnabled: true,
  });
  const recorderState = useAudioRecorderState(recorder, 1000);

  const [recordings, setRecordings] = useState<Recording[]>([]);
  const [loading, setLoading] = useState(true);
  const [stage, setStage] = useState<Stage>('idle');
  const [elapsedMs, setElapsedMs] = useState(0);
  const [error, setError] = useState<string | null>(null);
  // Kept apart from `error`: a recording that works but cannot survive the
  // lock screen has not failed, and the screen paints `error` in red.
  const [notice, setNotice] = useState<string | null>(null);

  const ticker = useRef<ReturnType<typeof setInterval> | null>(null);
  const polls = useRef<Map<string, ReturnType<typeof setInterval>>>(new Map());
  // When it began, as a wall-clock instant. The ticker below moves the number
  // on screen; this is what the duration is actually computed from, because a
  // phone that slept for twenty minutes fired no ticks at all.
  const startedAt = useRef<number | null>(null);
  // Read by the call-ended listener, which must not re-subscribe every time
  // somebody taps a different language.
  const callLanguage = useRef<string>('en-IN');

  const silence = useRef<SilenceWatch>(NO_SILENCE);

  // Watched only while recording, and only ever reported. A recording that
  // has gone silent is still a recording, and stopping it on the app's own
  // judgement would throw away the half that did work.
  useEffect(() => {
    if (stage !== 'recording') {
      silence.current = NO_SILENCE;
      return;
    }
    silence.current = observeLevel(silence.current, recorderState.metering, Date.now());
    if (silence.current.lost) setNotice(LOST_MICROPHONE);
    // `mediaServicesDidReset` is the platform saying outright that the audio
    // stack was torn out from under us, which needs no grace period.
    if (recorderState.mediaServicesDidReset) setNotice(LOST_MICROPHONE);
  }, [stage, recorderState.metering, recorderState.mediaServicesDidReset]);

  const stopTicker = useCallback(() => {
    if (ticker.current) clearInterval(ticker.current);
    ticker.current = null;
  }, []);

  // Only our own timers — see the note at the top about the recorder.
  useEffect(() => {
    const timers = polls.current;
    return () => {
      stopTicker();
      for (const timer of timers.values()) clearInterval(timer);
      timers.clear();
    };
  }, [stopTicker]);

  const refresh = useCallback(async () => {
    try {
      const result = await api.GET('/v1/recordings');
      if (result.data) setRecordings(result.data.recordings as Recording[]);
    } catch {
      // Leave what is on screen. A list that empties itself because one
      // refresh failed is worse than a slightly stale list.
    }
    setLoading(false);
  }, []);

  // --- waiting for the worker ----------------------------------------------
  const watch = useCallback((id: string) => {
    if (polls.current.has(id)) return;
    let seen = 0;

    const timer = setInterval(async () => {
      seen += 1;
      try {
        const result = await api.GET('/v1/recordings/{recording_id}', {
          params: { path: { recording_id: id } },
        });
        const updated = result.data as Recording | undefined;
        if (updated) {
          setRecordings((current) =>
            current.map((r) => (r.id === id ? { ...r, ...updated } : r)),
          );
          if (updated.status !== 'transcribing') {
            clearInterval(timer);
            polls.current.delete(id);
            return;
          }
        }
      } catch {
        // A dropped poll is not a failure — the next one is in four seconds.
      }
      // Long enough that something is plainly wrong. The job keeps running
      // either way; only the asking stops.
      if (seen > POLL_LIMIT) {
        clearInterval(timer);
        polls.current.delete(id);
      }
    }, POLL_MS);

    polls.current.set(id, timer);
  }, []);

  useEffect(() => {
    for (const recording of recordings) {
      if (recording.status === 'transcribing') watch(recording.id);
    }
  }, [recordings, watch]);

  // --- putting one on the server --------------------------------------------
  /**
   * The three steps, for a recording from anywhere.
   *
   * Used by both the recorder and by a file shared in from the phone's dialer,
   * because they differ only in where the bytes came from. Everything after
   * that — presign, upload straight to storage, attach — is identical, and two
   * copies of it would be two things to keep in step.
   *
   * Returns the created recording, or a sentence to show. A string rather than
   * a thrown error because every one of these failures is expected and has its
   * own message; throwing would make the caller catch to do the same thing.
   */
  const send = useCallback(
    async ({
      uri,
      kind,
      language,
      mimeType,
      durationMs,
      title,
      counterpartyText,
      contactUserId,
    }: {
      uri: string;
      kind: 'meeting' | 'call';
      language: string;
      mimeType: string;
      durationMs: number | null;
      title?: string;
      /**
       * Who a call was with, as far as the phone could tell. Sent on create
       * rather than patched on after, so a call recording is never visible in
       * a list without its counterparty. The server verifies the account link
       * and degrades it to the text when stale — see `service.start`.
       */
      counterpartyText?: string | null;
      contactUserId?: string | null;
    }): Promise<Recording | string> => {
      let bytes: Uint8Array;
      try {
        bytes = await new File(uri).bytes();
      } catch {
        // A shared file the app cannot open: the sending app handed over a URI
        // it did not grant us, or it has already been cleaned up.
        return 'That file could not be read. Try sharing it again.';
      }
      if (bytes.byteLength === 0) return 'That recording came back empty.';

      // 1. Somewhere to put it. The size is measured here rather than taken
      // from whoever supplied the file, because the presigned upload is capped
      // at exactly this number.
      const started = await api.POST('/v1/recordings', {
        body: {
          kind,
          language,
          mime_type: mimeType,
          size_bytes: bytes.byteLength,
          ...(title ? { title } : {}),
          ...(counterpartyText ? { counterparty_text: counterpartyText } : {}),
          ...(contactUserId ? { contact_user_id: contactUserId } : {}),
        },
      });
      if (started.error || !started.data) {
        return errorMessage(started.error, 'That recording could not be saved.');
      }
      const ticket = started.data;

      // 2. Straight into storage, never through the API. The same shape voice
      // uses: Expo's fetch builds the multipart body itself and its converter
      // accepts only a string, a Blob, or an object exposing `bytes()` — the
      // classic `{ uri, name, type }` descriptor throws.
      const form = new FormData();
      for (const [key, value] of Object.entries(ticket.fields)) form.append(key, value);
      form.append('file', {
        name: kind === 'call' ? 'call.m4a' : 'meeting.m4a',
        type: mimeType,
        bytes: () => Promise.resolve(bytes),
      } as unknown as Blob);

      const upload = await fetch(ticket.upload_url, { method: 'POST', body: form });
      if (!upload.ok) return 'The recording did not upload. Try again.';

      // 3. Tell the server it landed, which is what queues the reading.
      const attached = await api.POST('/v1/recordings/{recording_id}/attach', {
        params: { path: { recording_id: ticket.recording.id } },
        body: { duration_ms: durationMs },
      });
      if (attached.error || !attached.data) {
        return errorMessage(attached.error, 'That recording could not be read.');
      }
      return attached.data as Recording;
    },
    [],
  );

  /**
   * Import a file shared in from another app, as a call.
   *
   * The audio was recorded by the phone's own dialer. Tok-Tok's part starts
   * here, with a file somebody chose to hand over — so there is no recorder to
   * drive, no microphone to hold, and nothing to release.
   */
  const importShared = useCallback(
    async ({
      uri,
      mimeType,
      language,
      title,
      kind,
      durationMs,
      counterpartyText,
      contactUserId,
    }: {
      uri: string;
      mimeType: string;
      language: string;
      title?: string;
      /** For calls imported by call awareness: who it was with. */
      counterpartyText?: string | null;
      contactUserId?: string | null;
      /**
       * What this recording was. A dialer's call recording and a Zoom or Meet
       * export arrive through exactly the same share sheet and are the same
       * kind of file; only the person knows which it was.
       */
      kind: 'meeting' | 'call';
      /** Read off the audio itself, when the player managed to. */
      durationMs: number | null;
    }): Promise<Recording | string> => {
      setError(null);
      setStage('saving');
      try {
        const recording = await send({
          uri,
          kind,
          language,
          mimeType,
          // The share sheet does not report a duration for audio, so this is
          // read off the file by the player on the import screen. Null when
          // it could not be — a blank is honest, a guess is not.
          durationMs,
          title,
          counterpartyText,
          contactUserId,
        });
        if (typeof recording === 'string') {
          setError(recording);
          return recording;
        }
        setRecordings((current) => [recording, ...current]);
        watch(recording.id);
        return recording;
      } catch {
        setError(UNREACHABLE);
        return UNREACHABLE;
      } finally {
        setStage('idle');
      }
    },
    [send, watch],
  );

  // --- the call this phone is on --------------------------------------------
  /**
   * Record the active cellular call.
   *
   * A separate path from `start` because it is a separate thing: this captures
   * the telephony stream, both directions, and has no microphone underneath
   * it. On a device that will not allow it the native module refuses and this
   * surfaces the refusal rather than quietly recording a room.
   *
   * Everything after the audio exists is the shared path — `send` presigns,
   * uploads straight to storage and attaches, so original-before-analysis,
   * retry and playback all work here exactly as they do for a meeting.
   */
  const startCall = useCallback(async (): Promise<boolean> => {
    setError(null);
    setNotice(null);
    try {
      await callCapture.start();
    } catch (failure) {
      setError(
        failure instanceof Error && failure.message
          ? failure.message
          : 'That call could not be recorded.',
      );
      return false;
    }
    const began = Date.now();
    startedAt.current = began;
    setStage('recording');
    setElapsedMs(0);
    ticker.current = setInterval(() => setElapsedMs(elapsedFrom(began, Date.now())), 250);
    return true;
  }, []);

  const stopCall = useCallback(
    async (language: string): Promise<Recording | string> => {
      stopTicker();
      startedAt.current = null;
      setStage('saving');
      try {
        const captured = await callCapture.stop();
        const recording = await send({
          uri: captured.uri,
          kind: 'call',
          language,
          mimeType: captured.mimeType,
          durationMs: captured.durationMs,
        });
        if (typeof recording === 'string') {
          setError(recording);
          return recording;
        }
        setRecordings((current) => [recording, ...current]);
        watch(recording.id);
        return recording;
      } catch (failure) {
        const message =
          failure instanceof Error && failure.message
            ? failure.message
            : 'That call recording could not be saved.';
        setError(message);
        return message;
      } finally {
        setStage('idle');
        setElapsedMs(0);
      }
    },
    [send, stopTicker, watch],
  );

  // A call recording usually ends because the call did. Closing it out here
  // rather than waiting for somebody to press stop is the difference between
  // a saved recording and one abandoned in a cache directory.
  useEffect(() => {
    const subscription = callCapture.addCallEndedListener(() => {
      if (!callCapture.isRecording()) return;
      void stopCall(callLanguage.current);
    });
    return () => subscription.remove();
  }, [stopCall]);

  // --- recording ------------------------------------------------------------
  const start = useCallback(async () => {
    setError(null);
    setNotice(null);
    silence.current = NO_SILENCE;

    // The microphone, asked for explicitly and first.
    //
    // Every other path that records — a voice message, a voice note, "say it
    // instead" on a reminder — asks through `askForMicrophone`, and this one
    // did not. It went straight to `prepareToRecordAsync` and let whatever
    // happened happen: on a phone that had never granted the microphone that
    // means expo-audio raising its own prompt outside `aroundSystemUi` (so
    // the app lock challenges on the way back) or throwing, which arrived
    // here as "Could not start recording. Check the microphone permission." —
    // a message naming a permission nobody had been asked for.
    //
    // Three outcomes and not two, which is why this uses the shared helper:
    // "not now", "never again" and "this build cannot ask" are
    // indistinguishable from the response alone, and only one of them has
    // anything in Settings to change. See `microphone.ts`.
    const mic = await askForMicrophone();
    if (!mic.ok) {
      setError(microphoneMessage(mic.reason, 'record a meeting'));
      return;
    }

    // Asked before the recorder is touched. `prepareToRecordAsync` throws
    // outright when background recording is requested without notification
    // permission, and a meeting that does not record at all is a far worse
    // answer than one that records only while the app is open.
    const plan = planBackgroundRecording({
      platform: Platform.OS,
      notificationsGranted: await canRecordWhileHidden(),
    });
    try {
      await holdMicrophone({ inBackground: plan.inBackground });
      await recorder.prepareToRecordAsync();
      recorder.record();

      const began = Date.now();
      startedAt.current = began;
      setStage('recording');
      setElapsedMs(0);
      setNotice(plan.warning);

      // Only the label on screen. A tick that the operating system never let
      // run costs a stale second here and nothing else.
      ticker.current = setInterval(() => setElapsedMs(elapsedFrom(began, Date.now())), 250);
    } catch {
      startedAt.current = null;
      await releaseMicrophone();
      setStage('idle');
      setError('Could not start recording. Check the microphone permission.');
    }
  }, [recorder]);

  const cancel = useCallback(() => {
    stopTicker();
    startedAt.current = null;
    if (recorder.isRecording) void recorder.stop();
    void releaseMicrophone();
    setStage('idle');
    setElapsedMs(0);
    setNotice(null);
  }, [recorder, stopTicker]);

  const stop = useCallback(
    async (language: string) => {
      stopTicker();
      // From the clock, not from `elapsedMs`. That state is updated by an
      // interval React Native throttles in the background and stops once the
      // device sleeps, so on the journey this whole change exists for —
      // start, lock, wait, unlock, stop — it is frozen at the moment the
      // screen went dark. The recording is twenty minutes long; the state
      // says forty seconds.
      const began = startedAt.current;
      const durationMs = began === null ? elapsedMs : elapsedFrom(began, Date.now());
      startedAt.current = null;
      setStage('saving');

      let uri: string | null = null;
      try {
        await recorder.stop();
        uri = recorder.uri;
      } catch {
        setStage('idle');
        setError('That recording could not be saved.');
        return;
      } finally {
        await releaseMicrophone();
      }

      if (!uri) {
        setStage('idle');
        setError('That recording came back empty.');
        return;
      }

      try {
        const recording = await send({
          uri,
          kind: 'meeting',
          language,
          mimeType: RECORDING_MIME,
          durationMs,
        });
        if (typeof recording === 'string') {
          setError(recording);
          setStage('idle');
          return;
        }
        setRecordings((current) => [recording, ...current]);
        watch(recording.id);
        setStage('idle');
        setElapsedMs(0);
      } catch {
        setError(UNREACHABLE);
        setStage('idle');
      }
    },
    [elapsedMs, recorder, send, stopTicker, watch],
  );


  // --- one of them ----------------------------------------------------------
  const open = useCallback(async (id: string): Promise<Recording | null> => {
    try {
      const result = await api.GET('/v1/recordings/{recording_id}', {
        params: { path: { recording_id: id } },
      });
      return (result.data as Recording) ?? null;
    } catch {
      return null;
    }
  }, []);

  const playbackUrl = useCallback(async (id: string): Promise<string | null> => {
    try {
      const result = await api.GET('/v1/recordings/{recording_id}/audio', {
        params: { path: { recording_id: id } },
      });
      return result.data?.url ?? null;
    } catch {
      return null;
    }
  }, []);

  /**
   * Ask the server to read a recording again.
   *
   * Covers a reading that failed for the provider's reasons and a recording
   * whose upload landed but whose registration never did — both are audio
   * sitting in storage that nothing is going to read. The server decides
   * which, by asking storage rather than the status column.
   */
  const retry = useCallback(
    async (id: string): Promise<boolean> => {
      setError(null);
      try {
        const result = await api.POST('/v1/recordings/{recording_id}/retry', {
          params: { path: { recording_id: id } },
        });
        if (result.error || !result.data) {
          setError(errorMessage(result.error, 'That recording could not be read again.'));
          return false;
        }
        const recording = result.data as Recording;
        setRecordings((current) => current.map((r) => (r.id === id ? recording : r)));
        watch(id);
        return true;
      } catch {
        setError(UNREACHABLE);
        return false;
      }
    },
    [watch],
  );

  /**
   * Ask for this reading in another language.
   *
   * Cached on the server per language, so returning to one costs nothing. The
   * transcript is deliberately not translated — it is the record of what was
   * said, in the words it was said in.
   */
  const translate = useCallback(
    async (id: string, language: string): Promise<boolean> => {
      setError(null);
      try {
        const result = await api.POST('/v1/recordings/{recording_id}/translate', {
          params: { path: { recording_id: id } },
          body: { language },
        });
        if (result.error || !result.data) {
          setError(errorMessage(result.error, 'That could not be translated.'));
          return false;
        }
        const recording = result.data as Recording;
        setRecordings((current) => current.map((r) => (r.id === id ? recording : r)));
        return true;
      } catch {
        setError(UNREACHABLE);
        return false;
      }
    },
    [],
  );

  const rename = useCallback(async (id: string, title: string) => {
    // Renamed on screen first: the person typed it, and waiting on a round
    // trip to see their own words reads as the edit not saving.
    setRecordings((current) => current.map((r) => (r.id === id ? { ...r, title } : r)));
    try {
      await api.PATCH('/v1/recordings/{recording_id}', {
        params: { path: { recording_id: id } },
        body: { title },
      });
    } catch {
      // The next refresh is the correction.
    }
  }, []);

  /**
   * Say who each voice in a recording is.
   *
   * Sends the whole map: an absent label is a cleared one. Not optimistic,
   * unlike `rename` — the server does two things here, and the second one
   * (re-deciding who the tasks belong to) is not something the client can
   * predict. Pretending to know would mean showing a roster that then
   * changed under them, which is worse than a second of waiting.
   */
  const setSpeakers = useCallback(
    async (
      id: string,
      speakers: Record<string, { user_id?: string | null; name?: string | null }>,
    ): Promise<{ recording: Recording; moved: MovedTask[]; left_alone: number } | null> => {
      setError(null);
      try {
        const result = await api.PUT('/v1/recordings/{recording_id}/speakers', {
          params: { path: { recording_id: id } },
          body: { speakers },
        });
        if (result.error || !result.data) {
          setError(errorMessage(result.error, 'That could not be saved.'));
          return null;
        }
        const recording = result.data.recording as Recording;
        setRecordings((current) => current.map((r) => (r.id === id ? recording : r)));
        return {
          recording,
          moved: (result.data.moved ?? []) as MovedTask[],
          left_alone: result.data.left_alone ?? 0,
        };
      } catch {
        setError(UNREACHABLE);
        return null;
      }
    },
    [],
  );

  const remove = useCallback(async (id: string) => {
    setRecordings((current) => current.filter((r) => r.id !== id));
    try {
      await api.DELETE('/v1/recordings/{recording_id}', {
        params: { path: { recording_id: id } },
      });
    } catch {
      // It stays gone locally; the next refresh is the correction.
    }
  }, []);

  return {
    recordings,
    loading,
    stage,
    elapsedMs,
    error,
    setError,
    notice,
    start,
    stop,
    cancel,
    importShared,
    retry,
    translate,
    startCall,
    stopCall,
    callLanguage,
    open,
    playbackUrl,
    rename,
    setSpeakers,
    remove,
    refresh,
  };
}

/** "12:04" — minutes and seconds, which is how long a meeting is measured. */
export function formatDuration(ms: number): string {
  const total = Math.floor(ms / 1000);
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return `${minutes}:${String(seconds).padStart(2, '0')}`;
}
