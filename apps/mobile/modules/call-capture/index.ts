/**
 * Recording the call the phone is actually on.
 *
 * ## What this is, and what it is not
 *
 * This captures `MediaRecorder.AudioSource.VOICE_CALL` — the telephony
 * stream, carrying **both** the far end and the near end. It is not the
 * microphone, and it deliberately has no microphone fallback: a recording of
 * a room with a phone in it is a different artefact from a recording of a
 * call, and labelling one as the other would be a lie told by the file name.
 *
 * ## Why it will say no on your phone
 *
 * Opening that source requires `android.permission.CAPTURE_AUDIO_OUTPUT`,
 * which Android declares `signature|privileged`. It is granted only to
 * applications installed as part of the system image. There is no runtime
 * prompt, no developer setting, and no role — not even the default dialer,
 * whose documentation states it "must not have any calling capability, and
 * must consist solely of the user interface for calling" — that confers it.
 *
 * So on a normally installed build this module reports `not_privileged` and
 * refuses to start, for ever. That is the honest answer and it is the answer
 * on every stock device. It becomes `ok` when Tok-Tok is installed to
 * `/system/priv-app` with a matching `privapp-permissions` entry, shipped in
 * an OEM firmware image, or flashed as a Magisk/KernelSU module — see
 * `docs/cellular-call-capture.md`.
 *
 * ## Why the capability is a separate call
 *
 * `getAvailability` never touches the recorder. Screens need to know whether
 * to offer the control long before anybody presses it, and a capability check
 * that started a recording to find out would be a capability check with a
 * side effect.
 */
import { NativeModule, requireNativeModule } from 'expo';
import { Platform } from 'react-native';

import type {
  CallAwareness,
  CallCaptureAvailability,
  CallCaptureResult,
  CallEndedEvent,
  CallStateEvent,
  CaptureFailedEvent,
  MicProbeResult,
} from './src/CallCapture.types';

export * from './src/CallCapture.types';

type CallCaptureEvents = {
  onCallEnded: (event: CallEndedEvent) => void;
  onCaptureFailed: (event: CaptureFailedEvent) => void;
  onCallStateChanged: (event: CallStateEvent) => void;
};

declare class CallCaptureNativeModule extends NativeModule<CallCaptureEvents> {
  getAvailability(): CallCaptureAvailability;
  start(): Promise<void>;
  stop(): Promise<CallCaptureResult>;
  isRecording(): boolean;
  getCallAwareness(): CallAwareness;
  probeMicDuringCall(): Promise<MicProbeResult>;
}

/**
 * Absent off Android, where the module is not built at all.
 *
 * `requireNativeModule` throws rather than returning null, so this is a
 * try/catch instead of a null check — and an iOS build must still be able to
 * import a screen that mentions call capture.
 */
const native: CallCaptureNativeModule | null = (() => {
  if (Platform.OS !== 'android') return null;
  try {
    return requireNativeModule<CallCaptureNativeModule>('CallCapture');
  } catch {
    return null;
  }
})();

const UNSUPPORTED: CallCaptureAvailability = {
  available: false,
  reason: 'unsupported_platform',
  everPossible: false,
};

/**
 * Whether the call in progress could be recorded right now.
 *
 * Cheap and side-effect free. Safe to call on every render of a screen that
 * shows the control.
 */
export function getAvailability(): CallCaptureAvailability {
  return native?.getAvailability() ?? UNSUPPORTED;
}

/**
 * Begin capturing the active call.
 *
 * Rejects rather than degrading when the platform will not allow it. There is
 * no path here that quietly records something else.
 */
export async function start(): Promise<void> {
  if (!native) throw new Error('Call capture is not available on this platform.');
  return native.start();
}

/** Stop, and hand back the file. */
export async function stop(): Promise<CallCaptureResult> {
  if (!native) throw new Error('Call capture is not available on this platform.');
  return native.stop();
}

export function isRecording(): boolean {
  return native?.isRecording() ?? false;
}

/**
 * The call ended on its own.
 *
 * Always fires before the recorder is torn down, so a listener can still
 * collect the file. A call that ends is the normal way a call recording
 * finishes — far more common than somebody pressing stop.
 */
export function addCallEndedListener(listener: (event: CallEndedEvent) => void) {
  return native?.addListener('onCallEnded', listener) ?? { remove() {} };
}

export function addCaptureFailedListener(listener: (event: CaptureFailedEvent) => void) {
  return native?.addListener('onCaptureFailed', listener) ?? { remove() {} };
}

/**
 * Call awareness as the ladder of granted permissions leaves it.
 *
 * Never throws and never prompts. Off Android it reports every rung false,
 * which renders as the feature not existing — correct, since it does not.
 */
export function getCallAwareness(): CallAwareness {
  return (
    native?.getCallAwareness() ?? {
      phoneState: false,
      callLog: false,
      contacts: false,
      inCall: false,
      lastCall: null,
    }
  );
}

/**
 * Measure what the microphone yields during the call the phone is on now.
 *
 * The R1 probe: five seconds of raw PCM, peak and RMS reported, run while
 * standing on a real call with speakerphone on. Rejects with
 * `ERR_MIC_PROBE` and a reason (`no_active_call`,
 * `record_audio_not_granted`, `audio_record_refused`, `recording_refused`)
 * rather than measuring the wrong situation.
 */
export async function probeMicDuringCall(): Promise<MicProbeResult> {
  if (!native) throw new Error('Call capture is not available on this platform.');
  return native.probeMicDuringCall();
}

/**
 * Live call transitions, while the app is running.
 *
 * The receiver fires with or without a running app; this listener is the
 * running-app half. The durable half is `getCallAwareness().lastCall`.
 */
export function addCallStateListener(listener: (event: CallStateEvent) => void) {
  return native?.addListener('onCallStateChanged', listener) ?? { remove() {} };
}
