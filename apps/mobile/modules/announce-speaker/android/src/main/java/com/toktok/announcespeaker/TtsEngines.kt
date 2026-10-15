package com.toktok.announcespeaker

import android.content.Context
import android.content.Intent
import android.speech.tts.TextToSpeech
import android.util.Log

/**
 * Choosing which speech engine to ask, rather than taking the phone's default.
 *
 * ## Why this exists
 *
 * On a Galaxy the default engine is Samsung TTS, and Samsung TTS is a
 * *private* engine: it serves an allowlist of Samsung packages and refuses
 * everyone else. From the device log of the phone this was found on:
 *
 *     TextToSpeech: Create TextToSpeech : name[com.toktok.app]
 *     SamsungTTS:   com.toktok.app is invalid package.
 *     SamsungTTS:   [check_allowed_package] com.toktok.app is not allowed. [-4]
 *     TextToSpeech: com.toktok.app is not allowed to bind to private engine.
 *     TextToSpeech: getHighestRankedPublicEngineName = com.google.android.tts
 *     TextToSpeech: Sucessfully bound to com.google.android.tts
 *
 * This is why the TTS settings page demonstrates a working voice while the app
 * gets nothing: Samsung's own app is the one asking there.
 *
 * The framework does recover — it looks up the highest-ranked *public* engine
 * and binds that instead — but the recovery is not free and not quiet. It
 * costs a failed bind, a package lookup and a second bind before `onInit`
 * arrives, and whatever state the engine is in at that point is what a probe
 * run immediately afterwards will see.
 *
 * So the engine is named up front. Asking Google TTS directly skips the
 * refusal entirely, which makes initialisation one step instead of three and
 * makes the result the same every time.
 */
internal object TtsEngines {
  private const val GOOGLE = "com.google.android.tts"
  private const val TAG = "AnnounceSpeaker"

  /**
   * The engine to ask for, or null to accept whatever the phone defaults to.
   *
   * Null is a real answer and not a failure: a phone with no Google TTS and a
   * non-private default is perfectly able to speak, and naming an engine that
   * is not installed would break it. The framework's own fallback handles
   * everything this does not.
   */
  fun preferred(context: Context): String? {
    val installed = installedEngines(context)
    if (installed.isEmpty()) return null

    // Google TTS first, because it is the one engine that is both public and
    // present on essentially every phone this ships to, and because it is the
    // one the framework itself falls back to here.
    if (installed.contains(GOOGLE)) return GOOGLE

    // Otherwise let the platform choose. Guessing between unknown engines
    // would be guessing which of them is private, which is exactly the
    // question that cannot be answered from out here.
    return null
  }

  /** Every installed engine, by package name. */
  fun installedEngines(context: Context): List<String> =
    runCatching {
      context.packageManager
        .queryIntentServices(Intent(TextToSpeech.Engine.INTENT_ACTION_TTS_SERVICE), 0)
        .mapNotNull { it.serviceInfo?.packageName }
        .distinct()
    }.getOrElse {
      Log.w(TAG, "could not list speech engines: $it")
      emptyList()
    }
}
