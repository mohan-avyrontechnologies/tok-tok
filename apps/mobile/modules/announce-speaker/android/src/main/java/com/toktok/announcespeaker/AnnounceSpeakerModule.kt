package com.toktok.announcespeaker

import android.app.NotificationManager
import android.content.Context
import android.media.AudioManager
import android.os.Build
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
 *
 * A third job was added after a report of total silence that nothing in the
 * app could explain: reading back the four system conditions that decide
 * whether an announcement is audible. `announce-health.ts` is explicit that
 * it cannot see the notification volume, there being no JavaScript API for
 * it — and on the phone that prompted all of this, a device log eventually
 * showed `STREAM_NOTIFICATION muted: true, volume 0/15` while everything the
 * app could check was correct. The app had nothing to apologise for and no
 * way to say so. Now it does.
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

    /**
     * The four system conditions between an announcement and being heard.
     *
     * Read natively because none of them is reachable from JavaScript, and
     * the one that matters most — the notification stream's volume — is the
     * single likeliest reason somebody hears nothing. It is also invisible
     * from inside the app and separate from the volume most people mean by
     * "the volume": media and alarms have their own, and a phone can be loud
     * for both while silent for this.
     *
     * Reported as numbers rather than as a verdict. The same four values
     * decide whether the clip plays, whether the service speaks, and what the
     * settings screen should say, and those are three different questions —
     * `mayMakeSound` answers one of them and this answers none, deliberately.
     *
     * Synchronous: four local lookups, no engine, no I/O.
     */
    Function("getSoundState") { soundState() }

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
      // Named rather than defaulted — see `TtsEngines`. On a Galaxy the
      // default is Samsung TTS, which refuses third-party callers outright.
      val wanted = TtsEngines.preferred(context)
      engine =
        TextToSpeech(context, { status = it; ready.countDown() }, wanted)
      // Bounded, because an engine that never calls back would otherwise hang
      // a settings screen.
      //
      // Four seconds rather than two, and the reason is on the device log of
      // the phone this was debugged on:
      //
      //     TextToSpeech: Create TextToSpeech : name[com.toktok.app]
      //     SamsungTTS:   com.toktok.app is invalid package.
      //     SamsungTTS:   [check_allowed_package] com.toktok.app not allowed [-4]
      //     TextToSpeech: com.toktok.app is not allowed to bind to private engine.
      //     TextToSpeech: getHighestRankedPublicEngineName = com.google.android.tts
      //     TextToSpeech: Sucessfully bound to com.google.android.tts
      //
      // Samsung TTS is the system default on a Galaxy and is a *private*
      // engine: it serves allowlisted Samsung packages and refuses everyone
      // else outright. So a third-party app pays for a failed bind, a
      // fallback lookup, and a second bind to Google TTS before it has an
      // engine at all — and only then does `onInit` arrive. The old budget
      // covered one bind, not two.
      val answered = ready.await(4, java.util.concurrent.TimeUnit.SECONDS)

      if (!answered || status != TextToSpeech.SUCCESS) {
        android.util.Log.w(
          "AnnounceSpeaker",
          if (answered) "engine init failed: status=$status" else "engine never called back",
        )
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

      // Said out loud, because this answer decides which channel the server
      // sends on, and getting it wrong is an announcement nobody hears.
      // "It reported false" used to be indistinguishable from "it was never
      // asked".
      android.util.Log.i(
        "AnnounceSpeaker",
        "engine=${wanted ?: "default"} init=ok " +
          "voices=${if (spoken.isEmpty()) "none of en-IN/hi-IN/te-IN" else spoken.joinToString()}",
      )

      // An engine that initialised can speak. That is the claim now, and the
      // language list is reported alongside rather than gating it.
      //
      // It used to gate, and that is what silenced this phone. `onInit` came
      // back SUCCESS on a Galaxy with Google TTS bound and working, and
      // `isLanguageAvailable` still answered "no" for all three tags —
      // whether because the voice metadata had not loaded a few milliseconds
      // after init, or because only `en-US` data was installed. Either way
      // the phone reported "I cannot speak", the server believed it, and the
      // whole native path was never invoked: no silent channel, no data-only
      // push, no service, no `speak()`. The clip played, which is exactly
      // what was reported with the switch turned on.
      //
      // Claiming the capability is safe here in a way it would not have been
      // before, and the reason is the service: `startSpeaking` falls back to
      // the bundled clip when the engine fails or has no voice, so the worst
      // case of being wrong is the nameless clip — the same sound the phone
      // was making anyway — rather than silence.
      return mapOf(
        "available" to true,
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

  /**
   * What the system says right now. No judgement, just the readings.
   *
   * `-1` for anything this Android version will not answer, so a caller can
   * tell "off" from "not known" — reporting an unread value as zero would
   * have the settings screen confidently blame a volume it never saw.
   */
  private fun soundState(): Map<String, Any> {
    val audio = context.getSystemService(Context.AUDIO_SERVICE) as? AudioManager
    val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager

    return mapOf(
      // 0 is silent. The clip is a notification sound and the service speaks
      // on the same stream, so this one number silences every path at once.
      "notificationVolume" to
        (audio?.let { runCatching { it.getStreamVolume(AudioManager.STREAM_NOTIFICATION) }.getOrNull() } ?: -1),
      "notificationVolumeMax" to
        (audio?.let { runCatching { it.getStreamMaxVolume(AudioManager.STREAM_NOTIFICATION) }.getOrNull() } ?: -1),
      // RINGER_MODE_NORMAL is 2; silent and vibrate are 0 and 1. A separate
      // question from the volume: a phone on vibrate reports its notification
      // volume unchanged, and plays none of it.
      "ringerMode" to (audio?.ringerMode ?: -1),
      // INTERRUPTION_FILTER_ALL is 1. Anything else is Do Not Disturb in one
      // of its three strengths, which is the person saying no to this.
      "interruptionFilter" to
        (if (manager != null && Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
          runCatching { manager.currentInterruptionFilter }.getOrDefault(-1)
        } else {
          -1
        }),
    )
  }

  private companion object {
    /** The three `core/languages.py` defines. */
    val SPEAKABLE = listOf("en-IN", "hi-IN", "te-IN")
  }
}
