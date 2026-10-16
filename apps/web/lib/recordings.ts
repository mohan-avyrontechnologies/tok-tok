'use client';

/**
 * Recording a meeting, in a browser.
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
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import { api, errorMessage } from '@/lib/api';
import { RecorderError, VoiceRecorder } from '@/lib/recorder';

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
  /** What the summary is written in: the chip the person picked. */
  language: string;
  /**
   * What was actually spoken, when it is known. Null means nobody asked —
   * not "the same as `language`". See the server's column.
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
}

/** Summary, points and actions — the parts that can be translated. */
export interface Reading {
  summary: string;
  key_points: string[];
  action_items: ActionItem[];
  // The transcript, turn by turn. Optional because a translation can be made
  // without it — an hour of talking does not always fit through a model, and
  // losing the summary over that would be the wrong trade. Absent means
  // "show the words that were spoken".
  segments?: Segment[];
}

export type Stage = 'idle' | 'recording' | 'saving';

/** How often a transcribing recording is asked whether it is done yet. */
const POLL_MS = 4000;

/** Given up on after this. The job is still running; the screen stops asking. */
const POLL_LIMIT = 150;

export function useRecordings() {
  const [recordings, setRecordings] = useState<Recording[]>([]);
  const [loading, setLoading] = useState(true);
  const [stage, setStage] = useState<Stage>('idle');
  const [elapsedMs, setElapsedMs] = useState(0);
  const [level, setLevel] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const recorder = useRef<VoiceRecorder | null>(null);
  const ticker = useRef<ReturnType<typeof setInterval> | null>(null);
  const polls = useRef<Map<string, number>>(new Map());

  const refresh = useCallback(async () => {
    const { data } = await api.GET('/v1/recordings');
    if (data) setRecordings(data.recordings as Recording[]);
    setLoading(false);
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // --- waiting for the worker ----------------------------------------------
  const watch = useCallback((id: string) => {
    if (polls.current.has(id)) return;

    const timer = window.setInterval(async () => {
      const seen = (polls.current.get(id) ?? 0) + 1;
      polls.current.set(id, seen);

      const { data } = await api.GET('/v1/recordings/{recording_id}', {
        params: { path: { recording_id: id } },
      });
      const updated = data as Recording | undefined;
      if (updated) {
        setRecordings((current) =>
          current.map((r) => (r.id === id ? { ...r, ...updated } : r)),
        );
      }
      // Stop on a settled status, or when it has taken long enough that
      // something is plainly wrong. The job keeps running either way; only
      // the asking stops.
      if (!updated || updated.status !== 'transcribing' || seen > POLL_LIMIT) {
        window.clearInterval(timer);
        polls.current.delete(id);
      }
    }, POLL_MS);
  }, []);

  useEffect(() => {
    // Anything already transcribing when the page opened — a recording made
    // on the phone, or one left behind by a reload.
    for (const recording of recordings) {
      if (recording.status === 'transcribing') watch(recording.id);
    }
  }, [recordings, watch]);

  useEffect(() => {
    const timers = polls.current;
    return () => {
      for (const timer of timers.values()) window.clearInterval(timer);
      timers.clear();
    };
  }, []);

  // --- recording ------------------------------------------------------------
  const start = useCallback(async () => {
    setError(null);
    try {
      const device = new VoiceRecorder();
      await device.start(setLevel);
      recorder.current = device;
      setStage('recording');
      setElapsedMs(0);

      const began = Date.now();
      ticker.current = setInterval(() => setElapsedMs(Date.now() - began), 200);
    } catch (failure) {
      setError(
        failure instanceof RecorderError
          ? failure.message
          : 'Could not start recording. Check the microphone permission.',
      );
    }
  }, []);

  const cancel = useCallback(async () => {
    if (ticker.current) clearInterval(ticker.current);
    ticker.current = null;
    try {
      await recorder.current?.stop();
    } catch {
      // Already stopped, or never started. Either way there is nothing to
      // keep, and the person asked to throw it away.
    }
    recorder.current = null;
    setStage('idle');
    setElapsedMs(0);
  }, []);

  const stop = useCallback(async (language: string) => {
    if (ticker.current) clearInterval(ticker.current);
    ticker.current = null;

    const device = recorder.current;
    recorder.current = null;
    if (!device) return;

    setStage('saving');
    try {
      const { blob, mimeType, durationMs } = await device.stop();

      // 1. Somewhere to put it.
      const started = await api.POST('/v1/recordings', {
        body: {
          kind: 'meeting',
          language,
          mime_type: mimeType,
          size_bytes: blob.size,
        },
      });
      if (started.error || !started.data) {
        setError(errorMessage(started.error, 'That recording could not be saved.'));
        setStage('idle');
        return;
      }
      const ticket = started.data;

      // 2. Straight into storage, never through the API.
      const form = new FormData();
      for (const [key, value] of Object.entries(ticket.fields)) form.append(key, value);
      form.append('file', blob, 'meeting');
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
      setError('That recording could not be saved.');
      setStage('idle');
    }
  }, [watch]);

  // --- one of them ----------------------------------------------------------
  const open = useCallback(async (id: string): Promise<Recording | null> => {
    const { data } = await api.GET('/v1/recordings/{recording_id}', {
      params: { path: { recording_id: id } },
    });
    return (data as Recording) ?? null;
  }, []);

  const playbackUrl = useCallback(async (id: string): Promise<string | null> => {
    const { data } = await api.GET('/v1/recordings/{recording_id}/audio', {
      params: { path: { recording_id: id } },
    });
    return data?.url ?? null;
  }, []);

  const rename = useCallback(async (id: string, title: string) => {
    // Renamed on screen first: the person typed it, and waiting on a round
    // trip to see their own words reads as the edit not saving.
    setRecordings((current) => current.map((r) => (r.id === id ? { ...r, title } : r)));
    await api.PATCH('/v1/recordings/{recording_id}', {
      params: { path: { recording_id: id } },
      body: { title },
    });
  }, []);

  /**
   * Ask the server to read a recording again.
   *
   * Covers a reading that failed for the provider's reasons and a recording
   * whose upload landed but whose registration never did. Both are audio in
   * storage that nothing is going to read; the server works out which by
   * asking storage rather than the status column.
   */
  const retry = useCallback(
    async (id: string): Promise<boolean> => {
      setError(null);
      const { data, error: failure } = await api.POST(
        '/v1/recordings/{recording_id}/retry',
        { params: { path: { recording_id: id } } },
      );
      if (failure || !data) {
        setError(errorMessage(failure, 'That recording could not be read again.'));
        return false;
      }
      setRecordings((current) =>
        current.map((r) => (r.id === id ? (data as Recording) : r)),
      );
      watch(id);
      return true;
    },
    [watch],
  );

  /**
   * Ask for this reading in another language.
   *
   * Cached server-side per language, so the second visit to a language costs
   * nothing. Returns the whole recording because the response carries every
   * translation, not just the one requested.
   */
  const translate = useCallback(
    async (id: string, language: string): Promise<boolean> => {
      setError(null);
      const { data, error: failure } = await api.POST(
        '/v1/recordings/{recording_id}/translate',
        { params: { path: { recording_id: id } }, body: { language } },
      );
      if (failure || !data) {
        setError(errorMessage(failure, 'That could not be translated.'));
        return false;
      }
      setRecordings((current) =>
        current.map((r) => (r.id === id ? (data as Recording) : r)),
      );
      return true;
    },
    [],
  );

  const remove = useCallback(async (id: string) => {
    setRecordings((current) => current.filter((r) => r.id !== id));
    await api.DELETE('/v1/recordings/{recording_id}', {
      params: { path: { recording_id: id } },
    });
  }, []);

  return {
    recordings,
    loading,
    stage,
    elapsedMs,
    level,
    error,
    setError,
    start,
    stop,
    cancel,
    retry,
    translate,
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
