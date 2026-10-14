package com.toktok.announcespeaker

import android.content.Context
import android.speech.tts.TextToSpeech
import expo.modules.kotlin.exception.Exceptions
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition
import java.util.Locale

/**
 * The small part of speaking that JavaScript is involved in.
 *
 * Two jobs, and neither of them is speaking. The first is mirroring the
 * person's settings into somewhere the service can read them, because the
 * service runs in a process woken by Firebase that has no session and cannot
 * read `expo-secure-store`. The second is answering what this phone's engine
 * can actually do, which both the settings screen and the server need to
 * know — the server so it can stop sending a sound of its own.
 */
class AnnounceSpeakerModule : Module() {
  private val context: Context
    get() = appContext.reactContext ?: throw Exceptions.ReactContextLost()

  override fun definition() = ModuleDefinition {
    Name("AnnounceSpeaker")

    /**
     * What the engine has, asked without speaking a word.
     *
     * Synchronous because a settings screen asks while it renders and the
     * answer decides what it says, and because every input is a local query
     * against an engine that is already in the process.
     *
     * Building a `TextToSpeech` to ask is unavoidable — there is no static
     * way to enumerate voices — so it is shut down again immediately. The
     * cost is a few milliseconds and it is why this is not called per frame.
     */
    Function("getAvailability") { availability() }

    AsyncFunction("configure") { enabled: Boolean, rate: Double ->
      SpeakerSettings.put(context, rate = rate.toFloat(), enabled = enabled)
    }

    /**
     * Read a line now, so somebody can hear the speed they just chose.
     *
     * Goes through the same service as a real announcement rather than
     * speaking directly, so what the preview demonstrates is what will
     * actually happen — including the Do Not Disturb and volume checks. A
     * preview that spoke when a real announcement would not would be the
     * setting lying about itself.
     */
    AsyncFunction("preview") { line: String, language: String ->
      AnnounceSpeakerService.speak(context, line = line, language = language, clip = "")
    }
  }

  /**
   * Which of this product's languages the engine has a voice for.
   *
   * Checked per language rather than reported as one boolean, because the
   * common Indian phone has English and neither Hindi nor Telugu — and that
   * phone should speak English announcements and fall back to the recording
   * for the other two, rather than being told it cannot speak at all.
   */
  private fun availability(): Map<String, Any> {
    var engine: TextToSpeech? = null
    try {
      val ready = java.util.concurrent.CountDownLatch(1)
      var status = TextToSpeech.ERROR
      engine =
        TextToSpeech(context) {
          status = it
          ready.countDown()
        }
      // Bounded, because an engine that never calls back would otherwise hang
      // a settings screen. Two seconds is far longer than initialisation
      // takes and short enough not to look like a freeze.
      ready.await(2, java.util.concurrent.TimeUnit.SECONDS)

      if (status != TextToSpeech.SUCCESS) {
        return mapOf(
          "available" to false,
          "reason" to "no_engine",
          "languages" to emptyList<String>(),
        )
      }

      val spoken =
        SPEAKABLE.filter { tag ->
          val parts = tag.split("-")
          val locale = Locale(parts[0], parts.getOrElse(1) { "" })
          val answer = runCatching { engine.isLanguageAvailable(locale) }.getOrNull()
          answer != null &&
            answer != TextToSpeech.LANG_MISSING_DATA &&
            answer != TextToSpeech.LANG_NOT_SUPPORTED
        }

      return mapOf(
        "available" to spoken.isNotEmpty(),
        "reason" to if (spoken.isEmpty()) "no_voice" else "ok",
        "languages" to spoken,
      )
    } catch (_: Exception) {
      return mapOf(
        "available" to false,
        "reason" to "no_engine",
        "languages" to emptyList<String>(),
      )
    } finally {
      runCatching { engine?.shutdown() }
    }
  }

  private companion object {
    /** The three `core/languages.py` defines. */
    val SPEAKABLE = listOf("en-IN", "hi-IN", "te-IN")
  }
}
