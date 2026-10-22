package com.toktok.announcespeaker

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioAttributes
import android.media.AudioManager
import android.media.MediaPlayer
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.util.Log
import androidx.core.app.NotificationCompat
import java.util.Locale

/**
 * Reads one announcement out loud, then stops.
 *
 * This is what the bundled clips could never do: say the person's name. A
 * clip is recorded before any message exists, so the closed-app path has only
 * ever been able to say "You got a meeting message" while the open app said
 * "Hey Uday, you got a meeting message". The line is already in the push —
 * `announce_line`, built by the server with the name in it — and all that was
 * missing was something native to read it.
 *
 * ## What it will not do
 *
 * It does not speak over Do Not Disturb, a silenced ringer, or a channel the
 * person has turned off. That restraint is not politeness, it is parity: the
 * clip was played by the system as a notification sound, so Do Not Disturb,
 * the notification volume and the per-channel switch all applied to it for
 * free. Speaking from a service means every one of those has to be checked by
 * hand, and an app that talks through Do Not Disturb is an app people
 * uninstall.
 *
 * ## The order it tries things in
 *
 * 1. The engine, reading the full line with the name in it.
 * 2. The bundled clip, if the engine is missing, broken, or has no voice for
 *    the language. Nameless, and the behaviour this replaces — so the failure
 *    mode is the old feature rather than silence.
 *
 * The clip is also why the push that triggers this carries `announce_clip`.
 *
 * ## Why a foreground service for two seconds of speech
 *
 * Because the alternative does not survive. Android's background execution
 * limits kill a plain background service started from a push, and the
 * temporary allowlist a high-priority message grants is exactly wide enough
 * to start a foreground one. `shortService` is the type: a couple of seconds
 * of work that stops itself.
 */
class AnnounceSpeakerService : Service() {
  private var tts: TextToSpeech? = null
  private var player: MediaPlayer? = null
  private var wakeLock: PowerManager.WakeLock? = null

  /** Held so the engine's error callbacks can reach the clip to fall back to. */
  private var pendingClip: String = ""

  private val handler = Handler(Looper.getMainLooper())
  private var giveUp: Runnable? = null

  override fun onBind(intent: Intent?): IBinder? = null

  override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
    // Bound to a local rather than used through `intent` throughout. Kotlin
    // will not smart-cast a nullable parameter — and the early return below
    // is on the line being empty, not on the intent being absent, so it
    // proves nothing about the parameter either.
    val request = intent
    val line = request?.getStringExtra(EXTRA_LINE)?.trim().orEmpty()
    if (request == null || line.isEmpty()) {
      stopSelf()
      return START_NOT_STICKY
    }

    startForegroundQuietly()
    hold()

    // Re-checked here rather than only in the receiver, because the gap
    // between the two is a process start and the phone can have gone into Do
    // Not Disturb inside it.
    if (!mayMakeSound()) {
      finish()
      return START_NOT_STICKY
    }

    val language = request.getStringExtra(EXTRA_LANGUAGE)?.trim().orEmpty()
    val clip = request.getStringExtra(EXTRA_CLIP)?.trim().orEmpty()
    val chimed = request.getBooleanExtra(EXTRA_CHIMED, false)

    // A hard stop, whatever happens. Every failure path in `TextToSpeech` is
    // a callback that may never arrive — no engine, a voice that fails to
    // load, an utterance that silently never finishes — and a foreground
    // service left running would sit in the shade with a notification about
    // nothing.
    giveUp?.let(handler::removeCallbacks)
    giveUp = Runnable { finish() }
    handler.postDelayed(giveUp!!, GIVE_UP_MS)

    if (chimed) {
      // Let it ring, then speak.
      //
      // The chime is the guarantee: the system plays it whether or not this
      // process ever starts, so by the time this code runs it is already
      // sounding. Ducking it — which is what this service does to the spoken
      // clip — would cut off the one part that cannot fail, and speaking
      // over it puts a tone under the first syllable of somebody's name.
      //
      // The delay is the chime's own length. It is a wait inside a
      // foreground service that is allowed fifteen seconds, and the engine
      // takes a few hundred milliseconds to warm up inside it anyway.
      handler.postDelayed({ startSpeaking(line, language, clip, chimed = true) }, CHIME_MS)
    } else {
      startSpeaking(line, language, clip)
    }
    return START_NOT_STICKY
  }

  // --- deciding whether to make any sound at all ----------------------------

  /**
   * Whether this phone wants to be spoken to right now.
   *
   * Four questions, and all four used to be answered by the system on the
   * app's behalf because the sound belonged to a notification channel.
   */
  private fun mayMakeSound(): Boolean {
    if (!SpeakerSettings.enabled(this)) {
      // JavaScript has never confirmed this build should speak. Not the
      // announcement switch — that is the server's — but a local kill switch
      // that defaults to off, so an upgrade does not start talking before
      // the app has run once.
      Log.i(TAG, "declined: the app has not enabled speaking on this phone")
      return false
    }

    val manager = getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager
    val audio = getSystemService(Context.AUDIO_SERVICE) as? AudioManager

    // Do Not Disturb. `INTERRUPTION_FILTER_ALL` is the only value that means
    // "anything may interrupt"; priority, alarms-only and none all mean this
    // announcement is not what the person wants to hear, and an app that
    // talks through any of them is one people uninstall.
    if (manager != null && Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
      val filter = manager.currentInterruptionFilter
      if (filter != NotificationManager.INTERRUPTION_FILTER_ALL &&
        filter != NotificationManager.INTERRUPTION_FILTER_UNKNOWN
      ) {
        Log.i(TAG, "declined: Do Not Disturb (filter=$filter)")
        return false
      }
    }

    // A silenced or vibrate-only phone. The clip was a notification sound, so
    // this was handled for it; speech on a muted phone in a meeting is the
    // single worst thing this feature could do.
    if (audio != null && audio.ringerMode != AudioManager.RINGER_MODE_NORMAL) {
      Log.i(TAG, "declined: ringer is silent or vibrate (mode=${audio.ringerMode})")
      return false
    }

    // Notification volume at zero, which is most phones in a meeting and is
    // not the same question as the ringer mode.
    if (audio != null && audio.getStreamVolume(AudioManager.STREAM_NOTIFICATION) <= 0) {
      Log.i(TAG, "declined: notification volume is zero")
      return false
    }

    // The person turning off the announcement channel in system settings is
    // them saying no to exactly this. Checked against the channel the pushed
    // banner arrives on, because that is the one they would have found.
    if (manager != null && Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
      val channel = manager.getNotificationChannel(SILENT_CHANNEL)
      if (channel != null && channel.importance == NotificationManager.IMPORTANCE_NONE) {
        Log.i(TAG, "declined: the announcement channel is switched off")
        return false
      }
    }

    return true
  }

  /**
   * Stop the notification's own sound, as far as Android allows.
   *
   * Best effort by nature. There is no API that stops a notification sound
   * outright — the system plays it on its own player, outside this process —
   * so this asks for exclusive audio focus, which well-behaved playback
   * yields to, and removes the notification the sound came with.
   */
  private fun silenceTheClip(chimed: Boolean = false) {
    if (chimed) {
      // Nothing to silence, and everything to lose by trying. The chime is
      // deliberately audible and is the only sound guaranteed to play; it is
      // over before the voice starts.
      return
    }

    val audio = getSystemService(Context.AUDIO_SERVICE) as? AudioManager
    runCatching {
      @Suppress("DEPRECATION")
      audio?.requestAudioFocus(
        null,
        AudioManager.STREAM_NOTIFICATION,
        AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_EXCLUSIVE,
      )
    }.onFailure { Log.w(TAG, "could not take audio focus: $it") }

    // The banner carrying the clip. Tagged by conversation on the server, so
    // this cannot be addressed precisely from here without the id — and
    // cancelling the wrong one would remove a notification the person still
    // needs. Left alone deliberately: the sound is what we are replacing,
    // not the message.
  }

  // --- speaking -------------------------------------------------------------

  private fun startSpeaking(
    line: String,
    language: String,
    clip: String,
    chimed: Boolean = false,
  ) {
    // Held before the engine is built, because every way it can fail is a
    // callback that needs to know what to fall back to and cannot be handed
    // an argument.
    pendingClip = clip

    // The engine is named, not defaulted — see `TtsEngines`. A Galaxy
    // defaults to Samsung TTS, which refuses third-party callers; the
    // framework recovers to Google TTS by itself, but it costs a failed bind
    // and a lookup first, and this runs in a short foreground service with a
    // hard deadline. Asking the right engine directly is one step.
    val wanted = TtsEngines.preferred(this)
    Log.i(TAG, "speaking via ${wanted ?: "the default engine"}")

    // Take the clip's place rather than adding to it.
    //
    // The announcement always arrives on an audible channel, because a
    // silent one plus a service that never runs is silence — see the note in
    // `push.py`. What that channel plays is now one of two things, and they
    // want opposite treatment.
    //
    // A **chime** is left alone. It is half a second, it is already over or
    // nearly so, and it is the only sound guaranteed to have played at all.
    //
    // A **spoken clip** is ducked, because it is the same sentence this is
    // about to say properly and two voices saying it at once is the bug this
    // whole arrangement exists to avoid. Transient-exclusive audio focus asks
    // whatever is playing to stop; what cannot be undone is the fraction of a
    // second already out of the speaker, so a short overlap is possible and
    // accepted.
    silenceTheClip(chimed)

    val engine =
      TextToSpeech(
        this,
        { status ->
          if (status != TextToSpeech.SUCCESS) {
            // No engine at all, which is real on stripped builds and some
            // budget devices.
            Log.w(TAG, "engine init failed (status=$status); playing the clip")
            playClip(clip)
            return@TextToSpeech
          }
          if (!read(line, language)) {
            Log.w(TAG, "no voice for '$language'; playing the clip")
            playClip(clip)
          }
        },
        wanted,
      )
    tts = engine
  }

  /**
   * Hand the line to the engine. False when it cannot take it.
   *
   * Returning rather than throwing because every one of these is a normal
   * outcome on some phone: a language with no installed voice is the common
   * one in exactly the three languages this product cares about.
   */
  private fun read(line: String, language: String): Boolean {
    val engine = tts ?: return false

    val locale = localeFor(language)
    val availability = runCatching { engine.setLanguage(locale) }.getOrNull()
    if (availability == null ||
      availability == TextToSpeech.LANG_MISSING_DATA ||
      availability == TextToSpeech.LANG_NOT_SUPPORTED
    ) {
      // Hindi and Telugu are both routinely absent. Falling back to the
      // clip is better than reading Devanagari with an English voice, which
      // produces something nobody can follow.
      return false
    }

    runCatching { engine.setSpeechRate(SpeakerSettings.rate(this)) }

    engine.setOnUtteranceProgressListener(
      object : UtteranceProgressListener() {
        override fun onStart(utteranceId: String?) = Unit

        override fun onDone(utteranceId: String?) {
          // The normal end. Stopping here rather than on the timeout is what
          // keeps the service to about the length of the sentence.
          finish()
        }

        @Deprecated("The signature without errorCode is what older engines call.")
        override fun onError(utteranceId: String?) {
          playClip(pendingClip)
        }

        override fun onError(utteranceId: String?, errorCode: Int) {
          playClip(pendingClip)
        }
      },
    )

    // The notification stream, not the default. It is the stream the clip
    // played on and the one the person's notification volume controls, which
    // is the whole reason the volume check above is meaningful.
    val params = Bundle().apply {
      putInt(TextToSpeech.Engine.KEY_PARAM_STREAM, AudioManager.STREAM_NOTIFICATION)
    }

    val queued =
      runCatching {
          engine.speak(line, TextToSpeech.QUEUE_FLUSH, params, UTTERANCE_ID)
        }
        .getOrDefault(TextToSpeech.ERROR)
    return queued == TextToSpeech.SUCCESS
  }

  private fun localeFor(language: String): Locale =
    when {
      language.isEmpty() -> Locale("en", "IN")
      language.contains('-') -> {
        val parts = language.split('-')
        Locale(parts[0], parts.getOrElse(1) { "" })
      }
      else -> Locale(language)
    }

  /**
   * The bundled recording, which is what this used to be.
   *
   * Nameless — a clip cannot say "Uday" — so this is a worse announcement
   * than the spoken one and a far better one than silence. It is also the
   * exact behaviour of every build before this module, so the failure mode
   * here is "the old feature" rather than "a broken new one".
   */
  private fun playClip(clip: String) {
    if (clip.isEmpty()) {
      finish()
      return
    }

    val id = resources.getIdentifier(clip, "raw", packageName)
    if (id == 0) {
      finish()
      return
    }

    val attributes =
      AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_NOTIFICATION)
        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
        .build()

    player =
      runCatching {
          MediaPlayer().apply {
            setAudioAttributes(attributes)
            setDataSource(
              this@AnnounceSpeakerService,
              Uri.parse("android.resource://$packageName/raw/$clip"),
            )
            setOnCompletionListener { finish() }
            setOnErrorListener { _, _, _ ->
              finish()
              true
            }
            prepare()
            start()
          }
        }
        .getOrNull()

    if (player == null) finish()
  }

  // --- lifecycle ------------------------------------------------------------

  /**
   * The notification a foreground service is obliged to show.
   *
   * Deliberately as close to invisible as Android allows: MIN importance, no
   * sound, no badge, and gone the moment the service stops. The person is
   * already looking at the real announcement banner — a second entry saying
   * "speaking" would be the app narrating itself.
   */
  private fun startForegroundQuietly() {
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
      val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
      if (manager.getNotificationChannel(SERVICE_CHANNEL) == null) {
        manager.createNotificationChannel(
          NotificationChannel(
            SERVICE_CHANNEL,
            "Reading announcements",
            NotificationManager.IMPORTANCE_MIN,
          ).apply {
            description = "Shown for a moment while Tok-Tok reads an announcement aloud."
            setShowBadge(false)
            setSound(null, null)
            enableVibration(false)
          },
        )
      }
    }

    val notification =
      NotificationCompat.Builder(this, SERVICE_CHANNEL)
        .setContentTitle("Reading an announcement")
        .setSmallIcon(android.R.drawable.ic_lock_silent_mode_off)
        .setPriority(NotificationCompat.PRIORITY_MIN)
        .setSilent(true)
        .setShowWhen(false)
        .setVisibility(NotificationCompat.VISIBILITY_SECRET)
        .build()

    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
      startForeground(
        NOTIFICATION_ID,
        notification,
        ServiceInfo.FOREGROUND_SERVICE_TYPE_SHORT_SERVICE,
      )
    } else {
      startForeground(NOTIFICATION_ID, notification)
    }
  }

  private fun hold() {
    if (wakeLock?.isHeld == true) return
    val power = getSystemService(Context.POWER_SERVICE) as PowerManager
    wakeLock =
      power.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "toktok:announce-speaker").apply {
        setReferenceCounted(false)
        runCatching { acquire(GIVE_UP_MS + 5_000L) }
      }
  }

  /** Every exit goes through here, so nothing is left holding the speaker. */
  private fun finish() {
    giveUp?.let(handler::removeCallbacks)
    giveUp = null

    runCatching { tts?.stop() }
    runCatching { tts?.shutdown() }
    tts = null

    runCatching { player?.stop() }
    runCatching { player?.release() }
    player = null

    runCatching { if (wakeLock?.isHeld == true) wakeLock?.release() }
    wakeLock = null

    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
      stopForeground(STOP_FOREGROUND_REMOVE)
    } else {
      @Suppress("DEPRECATION")
      stopForeground(true)
    }
    stopSelf()
  }

  override fun onDestroy() {
    finish()
    super.onDestroy()
  }

  companion object {
    /** One tag for every line this service writes, so one grep finds them. */
    private const val TAG = "AnnounceSpeaker"

    private const val EXTRA_LINE = "line"
    private const val EXTRA_LANGUAGE = "language"
    private const val EXTRA_CLIP = "clip"
    private const val EXTRA_CHIMED = "chimed"

    private const val SERVICE_CHANNEL = "toktok.announce-speaker-v1"
    private const val NOTIFICATION_ID = 8_501
    private const val UTTERANCE_ID = "toktok-announcement"

    /**
     * The channel the pushed announcement banner arrives on for a phone that
     * speaks. Read only to ask whether the person has switched it off.
     *
     * Must match `CHANNELS.announceSilent` in `apps/mobile/lib/alarms.ts` and
     * `ANNOUNCE_SILENT_CHANNEL` in the push task.
     */
    const val SILENT_CHANNEL = "announce-silent-v1"

    /**
     * How long before the service gives up on its own.
     *
     * Every `TextToSpeech` failure is a callback that may never arrive, and
     * `shortService` is killed by the system at around three minutes anyway.
     * Fifteen seconds is several times the longest line this sends.
     */
    private const val GIVE_UP_MS = 15_000L

    /**
     * How long the chime takes, from `scripts/generate_chime.py`.
     *
     * Repeated here rather than measured because the file is in `res/raw`
     * and there is no cheap way to ask its length before playing it — and
     * because if the two ever disagree the symptom is small either way: a
     * fraction of overlap, or a fraction of silence between the tone and the
     * voice. Both are better than the alternative this replaced, which was
     * two voices at once.
     */
    private const val CHIME_MS = 550L

    fun speak(
      context: Context,
      line: String,
      language: String,
      clip: String,
      chimed: Boolean = false,
    ) {
      val intent =
        Intent(context, AnnounceSpeakerService::class.java).apply {
          putExtra(EXTRA_LINE, line)
          putExtra(EXTRA_LANGUAGE, language)
          putExtra(EXTRA_CLIP, clip)
          putExtra(EXTRA_CHIMED, chimed)
        }
      // From a high-priority Firebase message the app is briefly allowlisted,
      // which is what makes starting a foreground service from the
      // background legal here. Wrapped anyway: outside that window Android 12
      // and later throw `ForegroundServiceStartNotAllowedException`, and a
      // crash in a push handler would take the visible notification down
      // with it.
      runCatching {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
          context.startForegroundService(intent)
        } else {
          context.startService(intent)
        }
      }
    }
  }
}
