/**
 * Voice routing, from the phone's side.
 *
 * Every decision that matters — what was said, what it means in English, who
 * it is for, whether that is certain enough to send — is made by the backend,
 * by the same two endpoints the web app calls. This file records audio, posts
 * it, and relays the answers. There is no second pipeline here, and no
 * intent parsing in React Native.
 *
 * What comes back is always English. `/v1/ai/transcribe` has no field for the
 * speaker's own words, so there is nothing for this layer to leak.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AudioModule,
  RecordingPresets,
  setAudioModeAsync,
  useAudioRecorder,
  type AudioRecorder,
} from 'expo-audio';

import type { components } from '@toktok/api-client';

import { api, errorMessage } from './api';

export type Transcript = components['schemas']['TranscriptOut'];
export type Routing = components['schemas']['RoutingOut'];
export type RoutingTarget = components['schemas']['RoutingTargetOut'];
export type RoutingDelivery = components['schemas']['RoutingDelivery'];

/**
 * Where the flow is. Named stages rather than a pile of booleans, because
 * hearing, understanding and delivering fail differently and the screen has
 * to be able to say which one is happening.
 */
export type VoiceStage =
  | 'idle'
  | 'recording'
  | 'transcribing'
  | 'analysing'
  | 'deciding'
  | 'sending'
  | 'sent';

/** Android records AAC in an MPEG-4 container; the API allows this type. */
const RECORDING_MIME = 'audio/mp4';

export interface VoiceFlow {
  stage: VoiceStage;
  error: string | null;
  /** Peak level, 0–1, for the live waveform. */
  level: number;
  elapsedMs: number;
  routing: Routing | null;
  /** Chosen recipient per spoken name, for the ambiguous case. */
  chosen: Record<string, string>;
  undoLeft: number;
  deliveredTo: string[];
  start: () => Promise<void>;
  cancel: () => void;
  finish: () => Promise<void>;
  choose: (spoken: string, targetId: string) => void;
  confirm: () => Promise<void>;
  undo: () => Promise<void>;
  reset: () => void;
}

export function useVoiceFlow(onDelivered: () => void): VoiceFlow {
  const recorder: AudioRecorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);

  const [stage, setStage] = useState<VoiceStage>('idle');
  const [error, setError] = useState<string | null>(null);
  const [level, setLevel] = useState(0);
  const [elapsedMs, setElapsedMs] = useState(0);
  const [routing, setRouting] = useState<Routing | null>(null);
  const [chosen, setChosen] = useState<Record<string, string>>({});
  const [undoLeft, setUndoLeft] = useState(0);
  const [deliveredTo, setDeliveredTo] = useState<string[]>([]);
  const [sentRoutingId, setSentRoutingId] = useState<string | null>(null);

  const ticker = useRef<ReturnType<typeof setInterval> | null>(null);
  const countdown = useRef<ReturnType<typeof setInterval> | null>(null);

  const stopTicker = useCallback(() => {
    if (ticker.current) clearInterval(ticker.current);
    ticker.current = null;
  }, []);

  const stopCountdown = useCallback(() => {
    if (countdown.current) clearInterval(countdown.current);
    countdown.current = null;
  }, []);

  // The microphone must be released however this unmounts — a dialog
  // dismissed mid-recording otherwise leaves the OS recording indicator lit.
  useEffect(
    () => () => {
      stopTicker();
      stopCountdown();
      if (recorder.isRecording) void recorder.stop();
    },
    [recorder, stopTicker, stopCountdown],
  );

  const reset = useCallback(() => {
    stopTicker();
    stopCountdown();
    setStage('idle');
    setError(null);
    setLevel(0);
    setElapsedMs(0);
    setRouting(null);
    setChosen({});
    setUndoLeft(0);
    setDeliveredTo([]);
    setSentRoutingId(null);
  }, [stopTicker, stopCountdown]);

  // --- capture -------------------------------------------------------------
  const start = useCallback(async () => {
    setError(null);

    const permission = await AudioModule.requestRecordingPermissionsAsync();
    if (!permission.granted) {
      // Distinguish "not now" from "never again": a permanently denied
      // permission cannot be re-requested, and telling someone to tap allow
      // on a prompt that will never appear is worse than saying nothing.
      setError(
        permission.canAskAgain
          ? 'Tok-Tok needs the microphone to send a message by voice.'
          : 'Microphone access is off for Tok-Tok. Turn it on in Settings to send by voice.',
      );
      return;
    }

    try {
      // Without this Android records through the media route, which on many
      // devices yields a near-silent file that transcribes to nothing.
      await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true });
      await recorder.prepareToRecordAsync();
      recorder.record();
    } catch {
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
      // metering is dBFS: 0 is loudest, -160 silence. Mapped to 0–1 so the
      // bars respond to an ordinary speaking voice rather than only to a
      // shout.
      const db = typeof status.metering === 'number' ? status.metering : -160;
      setLevel(Math.max(0, Math.min(1, (db + 60) / 60)));
    }, 100);
  }, [recorder, stopTicker]);

  const cancel = useCallback(() => {
    stopTicker();
    setLevel(0);
    if (recorder.isRecording) void recorder.stop();
    setStage('idle');
  }, [recorder, stopTicker]);

  // --- hearing, understanding, delivering ----------------------------------
  const finish = useCallback(async () => {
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
    }

    if (!uri) {
      setStage('idle');
      setError('That recording could not be saved.');
      return;
    }

    // React Native's FormData takes a file descriptor rather than a Blob:
    // the runtime streams straight from the path, so a minute of audio never
    // sits in the JS heap.
    const form = new FormData();
    form.append('audio', {
      uri,
      name: 'utterance.m4a',
      type: RECORDING_MIME,
    } as unknown as Blob);

    let heard: Transcript;
    try {
      const result = await api.POST('/v1/ai/transcribe', {
        body: {} as never,
        bodySerializer: () => form,
      });
      if (result.error || !result.data) {
        setStage('idle');
        setError(errorMessage(result.error, 'Those words could not be made out.'));
        return;
      }
      heard = result.data as Transcript;
    } catch {
      setStage('idle');
      setError('Could not reach Tok-Tok. Check your connection.');
      return;
    }

    if (heard.stub) {
      // No engine configured. Saying so is better than presenting the
      // placeholder as though somebody had said it.
      setStage('idle');
      setError('Speech recognition is not set up yet, so this cannot be sent by voice.');
      return;
    }

    const english = heard.text.trim();
    if (!english) {
      setStage('idle');
      setError('That did not catch anything. Try again, a little closer.');
      return;
    }

    // --- who is it for ---
    setStage('analysing');
    let next: Routing;
    try {
      const result = await api.POST('/v1/ai/route', {
        // `language` is what was *spoken*, kept for the audit trail. The
        // transcript itself is already English.
        body: { transcript: english, language: heard.language },
      });
      if (result.error || !result.data) {
        setStage('idle');
        setError(errorMessage(result.error, 'Could not work out who that was for.'));
        return;
      }
      next = result.data as Routing;
    } catch {
      setStage('idle');
      setError('Could not reach Tok-Tok. Check your connection.');
      return;
    }

    setRouting(next);
    // Pre-select the leading candidate so an ambiguous result is one tap from
    // correct rather than a blank form. It is a starting point, not a
    // decision: nothing sends until the person confirms.
    setChosen(
      Object.fromEntries(
        next.targets
          .filter((target) => target.candidates.length > 0)
          .map((target) => [target.spoken, target.candidates[0]!.target_id]),
      ),
    );
    setStage('deciding');
  }, [recorder, stopTicker]);

  const beginUndoWindow = useCallback(
    (delivery: RoutingDelivery, names: string[]) => {
      setDeliveredTo(names);
      setUndoLeft(delivery.undo_seconds);
      setStage('sent');
      onDelivered();

      stopCountdown();
      countdown.current = setInterval(() => {
        setUndoLeft((left) => Math.max(0, left - 1));
      }, 1000);
    },
    [onDelivered, stopCountdown],
  );

  const confirm = useCallback(async () => {
    const current = routing;
    if (!current) return;

    const targetIds = current.targets
      .map((target) => chosen[target.spoken])
      .filter((id): id is string => Boolean(id));

    if (targetIds.length === 0) {
      setError('Choose who this is for.');
      return;
    }

    setStage('sending');
    setError(null);

    const names = current.targets
      .map((target) => target.candidates.find((c) => c.target_id === chosen[target.spoken]))
      .filter(Boolean)
      .map((candidate) => candidate!.display_name);

    try {
      const result = await api.POST('/v1/ai/routings/{routing_id}/confirm', {
        params: { path: { routing_id: current.id } },
        body: { target_ids: targetIds, message_body: current.message_body },
      });
      if (result.error || !result.data) {
        setStage('deciding');
        setError(errorMessage(result.error, 'That message did not send.'));
        return;
      }
      beginUndoWindow(result.data as RoutingDelivery, names);
    } catch {
      setStage('deciding');
      setError('Could not reach Tok-Tok. Check your connection.');
    }
  }, [routing, chosen, beginUndoWindow]);

  const undo = useCallback(async () => {
    const id = sentRoutingId ?? routing?.id;
    if (!id) return;
    stopCountdown();
    try {
      await api.POST('/v1/ai/routings/{routing_id}/undo', {
        params: { path: { routing_id: id } },
      });
    } catch {
      // The window is short and the server is the authority. Nothing useful
      // to say here that the refreshed thread will not show.
    }
    onDelivered();
    reset();
  }, [sentRoutingId, routing, stopCountdown, onDelivered, reset]);

  const choose = useCallback((spoken: string, targetId: string) => {
    setChosen((current) => ({ ...current, [spoken]: targetId }));
  }, []);

  // The window has closed: the message stands.
  useEffect(() => {
    if (stage === 'sent' && undoLeft === 0) stopCountdown();
  }, [stage, undoLeft, stopCountdown]);

  useEffect(() => {
    if (routing && stage === 'sent') setSentRoutingId(routing.id);
  }, [routing, stage]);

  return {
    stage,
    error,
    level,
    elapsedMs,
    routing,
    chosen,
    undoLeft,
    deliveredTo,
    start,
    cancel,
    finish,
    choose,
    confirm,
    undo,
    reset,
  };
}

export function formatDuration(ms: number): string {
  const total = Math.floor(ms / 1000);
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return `${minutes}:${seconds.toString().padStart(2, '0')}`;
}
