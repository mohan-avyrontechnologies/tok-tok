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
