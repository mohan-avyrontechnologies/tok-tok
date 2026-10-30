/**
 * Why a device can or cannot record the call it is on.
 *
 * An enum rather than a boolean because "no" has several meanings here and
 * they lead to different sentences. A device that will never be able to do
 * this needs a different answer from one that simply is not on a call yet,
 * and telling somebody to "try again" when the answer is permanent is worse
 * than telling them nothing.
 */
export type CallCaptureBlocker =
  /** The platform grants it. Recording can start. */
  | 'ok'
  /**
   * `CAPTURE_AUDIO_OUTPUT` is not held.
   *
   * The permanent one, and the usual one. That permission is
   * `signature|privileged` — Android grants it only to applications installed
   * as part of the system. No runtime prompt exists for it, no setting turns
   * it on, and being the default dialer does not confer it. On an ordinary
   * install this is always the answer.
   */
  | 'not_privileged'
  /**
   * The permission is held but the platform still refused the audio source.
   *
   * Separate from `not_privileged` because it means something different: the
   * install is privileged and the device declined anyway. Some OEM builds
   * remove the `VOICE_CALL` source outright.
   */
  | 'source_unavailable'
  /** No cellular call is in progress, so there is nothing to record. */
  | 'no_active_call'
  /** Something is already recording. */
  | 'busy'
  /** Not Android. */
  | 'unsupported_platform';

export interface CallCaptureAvailability {
  /** Whether `start` would work right now. */
  available: boolean;
  reason: CallCaptureBlocker;
  /**
   * Whether this device could *ever* do it, ignoring the current moment.
   *
   * The difference between "you are not on a call" and "this phone will never
   * be able to". Screens use it to decide between hiding a control and
   * explaining one.
   */
  everPossible: boolean;
}

export interface CallCaptureResult {
  /** A `file://` URI to the recorded audio. */
  uri: string;
  /** What was actually captured, measured by the recorder. */
  durationMs: number;
  mimeType: string;
}

/** Emitted when the call ends while recording, so the app can close it out. */
export interface CallEndedEvent {
  durationMs: number;
}

/** Emitted when capture stops for a reason that is not a person stopping it. */
export interface CaptureFailedEvent {
  reason: CallCaptureBlocker | 'recorder_error';
  message: string;
}

/**
 * What this install can know about calls, which is three runtime permissions
 * answered honestly plus whatever the receiver recorded last.
 *
 * Each `false` removes a rung of information, never the feature:
 * no `callLog` means no number, no `contacts` means a number with no name,
 * no `phoneState` means no call awareness at all — the share-sheet import
 * keeps working regardless.
 */
export interface CallAwareness {
  phoneState: boolean;
  callLog: boolean;
  contacts: boolean;
  /** Whether a cellular call is up right now. */
  inCall: boolean;
  /** The most recent completed call the receiver saw, or null. */
  lastCall: LastCall | null;
}

export interface LastCall {
  /** Empty string when the number could not be learned. */
  number: string;
  /** Empty string when contacts may not be read or nothing matched. */
  name: string;
  direction: 'incoming' | 'outgoing' | '';
  startedAt: number;
  endedAt: number;
  durationMs: number;
}

/**
 * A call state transition, forwarded live from the platform broadcast while
 * the app is running.
 *
 * `connected` for an outgoing call fires at OFFHOOK — dialling, not answer;
 * Android does not expose the answer moment to ordinary apps — and carries no
 * identity, because an outgoing number is only learnable from the call log
 * after the call. `ended` carries the full record. `missed` exists so a
 * prompt raised at `connected` can be withdrawn.
 */
export interface CallStateEvent {
  phase: 'connected' | 'ended' | 'missed';
  direction?: 'incoming' | 'outgoing' | '';
  number?: string;
  name?: string;
  startedAt?: number;
  endedAt?: number;
  durationMs?: number;
}

/**
 * The R1 measurement: what the microphone yields during a live call.
 *
 * `peak` is against 16-bit full scale (32767). The verdict bands are far
 * apart on purpose — `silenced` under 300 is electrical noise or a hard
 * mute, `alive` over 1000 is unambiguous speech, and `quiet` between the two
 * means: run it again and talk, before concluding anything.
 */
export interface MicProbeResult {
  verdict: 'alive' | 'quiet' | 'silenced';
  peak: number;
  rms: number;
  sampleRate: number;
  durationMs: number;
  audioMode: number;
  speakerphoneOn: boolean;
}
