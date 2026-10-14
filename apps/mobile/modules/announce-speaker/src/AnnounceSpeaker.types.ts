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
