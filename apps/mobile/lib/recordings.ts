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
import { RecordingPresets, useAudioRecorder, type AudioRecorder } from 'expo-audio';

import { api, errorMessage, UNREACHABLE } from './api';
import { canRecordWhileHidden, holdMicrophone, releaseMicrophone } from './audio';
import { elapsedMs as elapsedFrom, planBackgroundRecording } from './recording-session';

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

export interface Recording {
  id: string;
  kind: 'meeting' | 'call';
  title: string;
  status: 'pending' | 'transcribing' | 'ready' | 'failed';
  error: string | null;
  language: string;
  duration_ms: number | null;
  size_bytes: number | null;
  created_at: string;
  transcript?: string | null;
  summary?: string | null;
  segments?: Segment[];
  key_points?: string[];
  action_items?: ActionItem[];
}

export type Stage = 'idle' | 'recording' | 'saving';

const POLL_MS = 4000;
const POLL_LIMIT = 150;

/** Phones record m4a; the server's allowlist names it by its real type. */
const RECORDING_MIME = 'audio/mp4';

export function useRecordings() {
  const recorder: AudioRecorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);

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

  // --- recording ------------------------------------------------------------
  const start = useCallback(async () => {
    setError(null);
    setNotice(null);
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
        const file = new File(uri);
        const bytes = await file.bytes();

        // 1. Somewhere to put it.
        const started = await api.POST('/v1/recordings', {
          body: {
            kind: 'meeting',
            language,
            mime_type: RECORDING_MIME,
            size_bytes: bytes.byteLength,
          },
        });
        if (started.error || !started.data) {
          setError(errorMessage(started.error, 'That recording could not be saved.'));
          setStage('idle');
          return;
        }
        const ticket = started.data;

        // 2. Straight into storage, never through the API. The same shape
        // voice uses: Expo's fetch builds the multipart body itself and its
        // converter accepts only a string, a Blob, or an object exposing
        // `bytes()` — the classic `{ uri, name, type }` descriptor throws.
        const form = new FormData();
        for (const [key, value] of Object.entries(ticket.fields)) form.append(key, value);
        form.append('file', {
          name: 'meeting.m4a',
          type: RECORDING_MIME,
          bytes: () => Promise.resolve(bytes),
        } as unknown as Blob);

        const upload = await fetch(ticket.upload_url, { method: 'POST', body: form });
        if (!upload.ok) {
          setError('The recording did not upload. Try again.');
          setStage('idle');
          return;
        }

        // 3. Tell the server it landed, which is what queues the reading.
        const attached = await api.POST('/v1/recordings/{recording_id}/attach', {
          params: { path: { recording_id: ticket.recording.id } },
          body: { duration_ms: durationMs },
        });
        if (attached.error || !attached.data) {
          setError(errorMessage(attached.error, 'That recording could not be read.'));
          setStage('idle');
          return;
        }

        const recording = attached.data as Recording;
        setRecordings((current) => [recording, ...current]);
        watch(recording.id);
        setStage('idle');
        setElapsedMs(0);
      } catch {
        setError(UNREACHABLE);
        setStage('idle');
      }
    },
    [elapsedMs, recorder, stopTicker, watch],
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
    open,
    playbackUrl,
    rename,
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
