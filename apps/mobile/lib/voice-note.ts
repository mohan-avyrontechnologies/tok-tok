/**
 * Recording a voice note.
 *
 * Distinct from `voice.ts`, which records an utterance for Tok-Tok to
 * transcribe and *route* to whoever you named. This records audio to attach to
 * the conversation you are already in. Same microphone, different product: one
 * is dictation, the other is a message that happens to be sound.
 *
 * ## What is borrowed from `voice.ts`, deliberately
 *
 * Its microphone discipline, which that file learned the hard way and documents
 * at length:
 *
 * - the session is taken *before* `prepareToRecordAsync`, because without it
 *   Android records through the media route and many devices yield a nearly
 *   silent file;
 * - every path out releases it — finishing, cancelling, and failing — because
 *   stopping the recorder does not hand the microphone back, and a held session
 *   leaves Android's recording indicator lit over an app that has stopped;
 * - the unmount cleanup touches only our own timers. `useAudioRecorder` frees
 *   the native object in its own effect and that hook runs first, so reading
 *   `recorder.isRecording` afterwards throws "Cannot use shared object that was
 *   already released" while the sheet is being torn down.
 *
 * ## What it does differently
 *
 * Metering is switched on. `RecordingPresets.HIGH_QUALITY` does not set
 * `isMeteringEnabled`, and Android's native default is `false` — the recorder
 * then returns no metering at all, every reading is `undefined`, and
 * `peakFromMetering` reads each one as silence. A voice note's waveform is
 * supposed to be the shape of what was actually said, so this is the difference
 * between a real waveform and a flat line.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { AudioModule, RecordingPresets, useAudioRecorder, type AudioRecorder } from 'expo-audio';

import { holdMicrophone, releaseMicrophone } from './audio';
import { MAX_VOICE_DURATION_MS, bucketPeaks, peakFromMetering } from './attachments';

/**
 * What this phone records, stated rather than inferred.
 *
 * `audio/mp4` is in the server's audio allowlist; `audio/m4a`, which the `.m4a`
 * extension would suggest, is not. `voice.ts` carries the same constant for the
 * same reason.
 */
export const VOICE_NOTE_MIME = 'audio/mp4';

/** How often the level is sampled, and so how many peaks a second produces. */
const SAMPLE_MS = 100;

/** A finished recording, ready to upload. */
export interface VoiceNoteTake {
  uri: string;
  durationMs: number;
  /** 0–1 peaks, already reduced to within the server's cap. */
  peaks: number[];
}

export interface VoiceNoteRecorder {
  recording: boolean;
  /** How long so far, for the counter. */
  elapsedMs: number;
  /** The newest level, 0–1, for the live bars. */
  level: number;
  /** Everything sampled so far, so the bars can show the shape as it grows. */
  peaks: number[];
  /** True once the ten-minute limit stopped the capture on its own. */
  atLimit: boolean;
  error: string | null;
  start: () => Promise<void>;
  /** Stop and keep it. Null if there was nothing usable. */
  stop: () => Promise<VoiceNoteTake | null>;
  /** Stop and throw it away. */
  cancel: () => void;
  clearError: () => void;
}

export function useVoiceNoteRecorder(): VoiceNoteRecorder {
  // Metering on — see the note at the top of this file. Without it the waveform
  // is a flat line and nobody can tell the recorder is hearing them.
  const recorder: AudioRecorder = useAudioRecorder({
    ...RecordingPresets.HIGH_QUALITY,
    isMeteringEnabled: true,
  });

  const [recording, setRecording] = useState(false);
  const [elapsedMs, setElapsedMs] = useState(0);
  const [level, setLevel] = useState(0);
  const [peaks, setPeaks] = useState<number[]>([]);
  const [atLimit, setAtLimit] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ticker = useRef<ReturnType<typeof setInterval> | null>(null);
  const startedAt = useRef(0);
  /**
   * The peaks, held in a ref as well as in state.
   *
   * `stop` needs the complete list the instant it is called, and reading it
   * from state there would get whatever the last render saw — up to one sample
   * behind, and on a very short recording possibly empty.
   */
  const collected = useRef<number[]>([]);

  const stopTicker = useCallback(() => {
    if (ticker.current) clearInterval(ticker.current);
    ticker.current = null;
  }, []);

  // Only our own timer. The recorder is deliberately not touched here; see the
  // note at the top of this file.
  useEffect(() => () => stopTicker(), [stopTicker]);

  const start = useCallback(async () => {
    setError(null);

    const permission = await AudioModule.requestRecordingPermissionsAsync();
    if (!permission.granted) {
      // "Not now" and "never again" need different sentences: a permanently
      // denied permission cannot be re-requested, so telling somebody to tap
      // allow on a prompt that will never appear is worse than saying nothing.
      setError(
        permission.canAskAgain
          ? 'Tok-Tok needs the microphone to record a voice note.'
          : 'Microphone access is off for Tok-Tok. Turn it on in Settings to send a voice note.',
      );
      return;
    }

    try {
      // Before preparing, not after. See the note at the top of this file.
      await holdMicrophone();
      await recorder.prepareToRecordAsync();
      recorder.record();
    } catch {
      await releaseMicrophone();
      setError('Could not start recording. Try again.');
      return;
    }

    collected.current = [];
    setPeaks([]);
    setElapsedMs(0);
    setLevel(0);
    setAtLimit(false);
    setRecording(true);

    // Measured from two instants rather than counted by the ticker: a phone
    // that sleeps stops delivering timer callbacks, and a counted total would
    // under-report by however long it slept. `recordings.ts` says the same.
    startedAt.current = Date.now();

    stopTicker();
    ticker.current = setInterval(() => {
      const status = recorder.getStatus();
      const peak = peakFromMetering(status.metering);
      collected.current.push(peak);
      setLevel(peak);
      setPeaks([...collected.current]);

      const elapsed = Date.now() - startedAt.current;
      setElapsedMs(elapsed);

      // At the limit, stop *capturing* — not merely stop counting.
      //
      // `duration_ms` has a maximum of exactly this, so a longer recording
      // would be refused outright: stopping here is kinder than letting
      // somebody talk for eleven minutes and then telling them no, which is
      // what the web still does. The take is kept, not discarded.
      //
      // The recorder itself has to stop, or the file keeps growing while the
      // duration we send stays pinned at ten minutes — a voice note that
      // claims 10:00 and plays for 11 is worse than one that was cut off.
      if (elapsed >= MAX_VOICE_DURATION_MS) {
        stopTicker();
        setAtLimit(true);
        if (recorder.isRecording) void recorder.stop();
        // And hand the microphone back. Stopping does not do it, and the take
        // may now sit unsent for as long as somebody takes to decide — all of
        // it with Android's recording indicator lit over an app that has
        // stopped recording. `lib/audio.ts` exists because of exactly this.
        // Calling it again from `stop` is harmless: it never throws and the
        // mode it sets is the mode it would already be in.
        void releaseMicrophone();
      }
    }, SAMPLE_MS);
  }, [recorder, stopTicker]);

  const stop = useCallback(async (): Promise<VoiceNoteTake | null> => {
    stopTicker();
    setRecording(false);
    setLevel(0);

    const durationMs = Math.min(MAX_VOICE_DURATION_MS, Date.now() - startedAt.current);

    let uri: string | null = null;
    try {
      // The limit may have stopped it already; stopping a stopped recorder is
      // not something to rely on, and `uri` is readable either way.
      if (recorder.isRecording) await recorder.stop();
      uri = recorder.uri;
    } catch {
      setError('That recording could not be saved.');
      return null;
    } finally {
      // `finally`, so the microphone comes back whether the stop succeeded or
      // threw. This is the path the send button takes, and it is the one that
      // matters most.
      await releaseMicrophone();
    }

    if (!uri) {
      setError('That recording could not be saved.');
      return null;
    }

    // A tap that starts and stops a recorder in the same moment produces a file
    // with nothing in it. The server would take it and the recipient would get
    // a voice note that plays silence, so it is refused here instead.
    if (durationMs < SAMPLE_MS * 3) {
      setError('That was too short to send. Hold while you speak.');
      return null;
    }

    return {
      uri,
      durationMs,
      // Reduced to the server's cap, which also happens to be far more bars
      // than any phone draws.
      peaks: bucketPeaks(collected.current),
    };
  }, [recorder, stopTicker]);

  const cancel = useCallback(() => {
    stopTicker();
    setRecording(false);
    setLevel(0);
    setPeaks([]);
    setAtLimit(false);
    collected.current = [];
    if (recorder.isRecording) void recorder.stop();
    // Stopping does not hand the microphone back; only this does. Without it
    // Android keeps its recording indicator lit and the person who just tapped
    // cancel has every reason to think nothing happened.
    void releaseMicrophone();
  }, [recorder, stopTicker]);

  const clearError = useCallback(() => setError(null), []);

  return {
    recording,
    elapsedMs,
    level,
    peaks,
    atLimit,
    error,
    start,
    stop,
    cancel,
    clearError,
  };
}
