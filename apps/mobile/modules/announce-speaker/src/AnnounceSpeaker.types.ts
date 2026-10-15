/** Why a phone cannot read an announcement aloud. */
export type SpeakerBlocker =
  /** It can. */
  | 'ok'
  /** No `TextToSpeech` engine is installed at all. */
  | 'no_engine'
  /** An engine, but no voice for any language this product speaks. */
  | 'no_voice'
  /** Not Android, where this module does not exist. */
  | 'unsupported_platform';

export interface SpeakerAvailability {
  /** Whether the engine could read a line right now. */
  available: boolean;
  reason: SpeakerBlocker;
  /**
   * The language tags the engine has a voice for, of the ones this product
   * uses. A phone with English and no Telugu speaks one and falls back to the
   * recording for the other, which is worth knowing on a settings screen.
   */
  languages: string[];
}

/**
 * What the system says about whether a sound can be made right now.
 *
 * Numbers rather than a verdict, because the same four readings answer three
 * different questions — whether the clip plays, whether the service speaks,
 * and what a settings screen should say — and a boolean would have to pick
 * one. `announce-health.ts` turns these into sentences.
 *
 * `-1` means this Android version would not answer, which is not the same as
 * zero and must not be reported as "off".
 */
export interface SpeakerSoundState {
  /** 0 silences every announcement path at once. -1 is unknown. */
  notificationVolume: number;
  notificationVolumeMax: number;
  /** `AudioManager.RINGER_MODE_*`: 0 silent, 1 vibrate, 2 normal. */
  ringerMode: number;
  /** `NotificationManager.INTERRUPTION_FILTER_*`: 1 is "anything may". */
  interruptionFilter: number;
}
