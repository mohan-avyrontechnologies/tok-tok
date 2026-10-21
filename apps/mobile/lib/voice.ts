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
  useAudioRecorder,
  type AudioRecorder,
} from 'expo-audio';

import { microphoneMessage } from './microphone';
import { askForMicrophone } from './microphone-prompt';
import { File } from 'expo-file-system';

import type { components } from '@toktok/api-client';

import { api, errorMessage } from './api';
import { holdMicrophone, releaseMicrophone } from './audio';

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

/** How long each half took, for the sheet and for a bug report. */
export interface VoiceTiming {
  transcribeMs: number;
  /** Null when there was nothing to route — a thread knows its recipient. */
  routeMs: number | null;
}

export interface VoiceFlow {
  stage: VoiceStage;
  /** Null until the words come back. */
  timing: VoiceTiming | null;
  error: string | null;
  /** Peak level, 0–1, for the live waveform. */
  level: number;
  elapsedMs: number;
  routing: Routing | null;
  /**
   * What was heard, available the moment the recogniser answers.
   *
   * Held on the flow rather than in a local inside `finish`, so the sheet can
   * show the words while the model is still working out who they are for.
   * Those are two external calls in sequence — a couple of seconds each — and
   * until now both of them were spent staring at a spinner, which made the
   * pipeline feel like the sum of its parts rather than the half of it
   * anybody is waiting on.
   */
  transcript: string | null;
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

/**
 * Where a spoken message is going, when that is not a question.
 *
 * Passed by the thread screen, which knows: being inside a conversation is
 * what "who is this for" was asking about. From the Chats list there is
 * nothing to infer and this is absent, so the routing model runs as before.
 */
export interface KnownDestination {
  /** Send the transcript. Resolves when it is on its way. */
  send: (text: string) => Promise<void>;
  /** What to call it on screen, so the sheet can say where it went. */
  label: string;
}

export function useVoiceFlow(
  onDelivered: () => void,
  destination?: KnownDestination,
): VoiceFlow {
  // `isMeteringEnabled` is not part of `HIGH_QUALITY`, and Android's native
  // default is false — `AudioRecorder.kt` then returns no metering at all. So
  // `status.metering` below was always `undefined`, `level` was always 0, and
  // the live bars in the voice sheet never moved however loudly anybody spoke,
  // despite being the only thing on screen that says the microphone is working.
  const recorder: AudioRecorder = useAudioRecorder({
    ...RecordingPresets.HIGH_QUALITY,
    isMeteringEnabled: true,
  });

  const [stage, setStage] = useState<VoiceStage>('idle');
  const [error, setError] = useState<string | null>(null);
  const [level, setLevel] = useState(0);
  const [elapsedMs, setElapsedMs] = useState(0);
  const [routing, setRouting] = useState<Routing | null>(null);
  const [transcript, setTranscript] = useState<string | null>(null);
  const [timing, setTiming] = useState<VoiceTiming | null>(null);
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

  // Only our own timers. The recorder is deliberately *not* touched here.
  //
  // `useAudioRecorder` builds it with `useReleasingSharedObject`, which
  // releases the native object in its own unmount effect — and that hook is
  // called above this one, so React runs its cleanup first. Reading
  // `recorder.isRecording` afterwards touches a freed handle and throws
  // "Cannot use shared object that was already released", which surfaces as
  // a render error while the sheet is being torn down.
  //
  // The microphone still gets freed: releasing the recorder stops it. Doing
  // it ourselves was never necessary, only a race we lose.
  useEffect(
    () => () => {
      stopTicker();
      stopCountdown();
    },
    [stopTicker, stopCountdown],
  );

  const reset = useCallback(() => {
    stopTicker();
    stopCountdown();
    setStage('idle');
    setError(null);
    setLevel(0);
    setElapsedMs(0);
    setRouting(null);
    // Cleared with everything else, so a second utterance never shows the
    // first one's words while the new ones are still being heard.
    setTranscript(null);
    setChosen({});
    setUndoLeft(0);
    setDeliveredTo([]);
    setSentRoutingId(null);
  }, [stopTicker, stopCountdown]);

  // --- capture -------------------------------------------------------------
  const start = useCallback(async () => {
    setError(null);

    // Three outcomes, not two. "Never again" and "this build cannot ask"
    // are indistinguishable from the response alone — both come back
    // refusing — and only one of them has anything in Settings to change.
    const mic = await askForMicrophone();
    if (!mic.ok) {
      setError(microphoneMessage(mic.reason, 'send a message by voice'));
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
    // Stopping the recorder does not hand the microphone back; only this
    // does. Without it Android keeps showing its recording indicator, and
    // the person who just tapped Cancel has every reason to believe it
    // did nothing.
    void releaseMicrophone();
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

    let heard: Transcript;
    // Per-stage timings, because "the voice pipeline is slow" is two
    // sequential external calls and only one of them can be the slow one.
    // Logged rather than reported: `adb logcat -s ReactNativeJS | grep
    // "\[voice\]"` gives real numbers off a real phone on a real network,
    // which is the only place this can honestly be measured.
    const startedAt = Date.now();
    try {
      const result = await api.POST('/v1/ai/transcribe', {
        body: {} as never,
        bodySerializer: () => form,
      });
      if (result.error || !result.data) {
        // eslint-disable-next-line no-console
        console.warn(`[voice] transcribe refused: ${JSON.stringify(result.error) ?? 'no body'}`);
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

    const heardAt = Date.now();
    const transcribeMs = heardAt - startedAt;
    // eslint-disable-next-line no-console
    console.log(`[voice] transcribe ${transcribeMs}ms`);

    const english = heard.text.trim();
    if (!english) {
      setStage('idle');
      setError('That did not catch anything. Try again, a little closer.');
      return;
    }

    // Shown before anything else happens to it, including before the
    // decision about where it goes. The words are the thing the speaker
    // wants to check, and a misheard name is visible here seconds before any
    // card could show it.
    setTranscript(english);
    setTiming({ transcribeMs, routeMs: null });

    // --- the short path ---
    //
    // Inside a thread there is no question to ask: this goes to the
    // conversation that is on screen. That skips the routing call entirely,
    // which is the slow half — a second model call, seconds long, for a
    // decision already made by being in the thread.
    if (destination) {
      setStage('sending');
      try {
        await destination.send(english);
      } catch {
        setStage('idle');
        setError('That could not be sent. The words are above; try again.');
        return;
      }
      // eslint-disable-next-line no-console
      console.log(`[voice] sent to ${destination.label} ${Date.now() - heardAt}ms`);
      setStage('sent');
      onDelivered();
      return;
    }

    // --- who is it for ---
    //
    // Only from the Chats list. The transcript is already on screen (above),
    // so this wait happens with something to read rather than with a
    // spinner.
    setStage('analysing');
    let next: Routing;
    try {
      const result = await api.POST('/v1/ai/route', {
        // `language` is what was *spoken*, kept for the audit trail. The
        // transcript itself is already English.
        body: { transcript: english, language: heard.language },
      });
      if (result.error || !result.data) {
        // Logged, because the sentence on screen is a fallback and a
        // fallback hides which of several things went wrong. This failed in
        // the field and the error body was the one thing nobody had — the
        // same shape of gap as the geofence crossing that logged nothing
        // until after the await.
        // eslint-disable-next-line no-console
        console.warn(`[voice] route refused: ${JSON.stringify(result.error) ?? 'no body'}`);
        setStage('idle');
        // Two different sentences, because they are two different problems
        // and the first report of this could not tell them apart. Every
        // refusal this server makes carries a `message`; no error *and* no
        // data means the answer itself could not be read — a gateway page, an
        // empty body, a status the schema does not describe — and "could not
        // work out who that was for" sends somebody to check their contacts
        // for a fault that is nothing to do with them.
        setError(
          result.error
            ? errorMessage(result.error, 'Could not work out who that was for.')
            : 'Tok-Tok could not read the answer to that. Try once more.',
        );
        return;
      }
      next = result.data as Routing;
    } catch {
      setStage('idle');
      setError('Could not reach Tok-Tok. Check your connection.');
      return;
    }

    const routeMs = Date.now() - heardAt;
    // eslint-disable-next-line no-console
    console.log(`[voice] route ${routeMs}ms`);
    setTiming({ transcribeMs, routeMs });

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
    transcript,
    timing,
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
