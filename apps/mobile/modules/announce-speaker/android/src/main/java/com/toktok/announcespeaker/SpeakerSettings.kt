package com.toktok.announcespeaker

import android.content.Context
import android.content.SharedPreferences
import android.os.Build

/**
 * The settings the speaking service needs, in a place it can read them from.
 *
 * ## Why they are copied rather than read where they live
 *
 * The person's choices live in two places JavaScript owns: the announcement
 * switch and category list are on the server, and the speaking speed is in
 * `expo-secure-store` on the phone. Neither is reachable from here. This runs
 * in a process woken by Firebase with no React context, no session and no
 * network — so anything it needs has to have been written down beforehand.
 *
 * So JavaScript mirrors them in, through `AnnounceSpeakerModule`, whenever
 * they change and on every launch. A mirror can go stale by exactly one app
 * launch, and what that costs is one announcement read at the old speed.
 *
 * The switch and the category list are deliberately *not* mirrored. Those are
 * enforced on the server, which is what decides whether to put an
 * announcement in the push at all — so a line arriving here has already
 * passed them. Copying them would mean two places to be wrong.
 *
 * Device-protected storage, like `AlarmStore`: a push can arrive before the
 * phone has been unlocked since booting, and credential-encrypted preferences
 * do not exist yet at that point.
 */
internal object SpeakerSettings {
  private const val NAME = "toktok.announce-speaker"
  private const val RATE = "rate"
  private const val ENABLED = "enabled"

  /** `expo-speech`'s own default, and the `slow` setting's rate. */
  const val DEFAULT_RATE = 0.7f

  private fun prefs(context: Context): SharedPreferences {
    val storage =
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
        context.createDeviceProtectedStorageContext()
      } else {
        context
      }
    return storage.getSharedPreferences(NAME, Context.MODE_PRIVATE)
  }

  /**
   * How fast to read, where 1.0 is the engine's own pace.
   *
   * Clamped to what `TextToSpeech.setSpeechRate` treats as sane. Below about
   * 0.1 it stops producing audio at all, and the settings screen only offers
   * 0.7, 0.85 and 1.0 — so these bounds exist to catch a corrupt value, not
   * to second-guess a choice.
   */
  fun rate(context: Context): Float =
    prefs(context).getFloat(RATE, DEFAULT_RATE).coerceIn(0.5f, 2.0f)

  /**
   * Whether speaking is turned on for this phone at all.
   *
   * Defaults to *false*, which is the opposite of how it reads. This is not
   * the announcement switch — that one lives on the server. It is whether
   * JavaScript has ever confirmed that this build should speak, and a `false`
   * simply means nothing has said so yet. Speaking by default would mean an
   * upgrade starts talking out loud before the app has run once.
   */
  fun enabled(context: Context): Boolean = prefs(context).getBoolean(ENABLED, false)

  fun put(context: Context, rate: Float?, enabled: Boolean?) {
    prefs(context).edit().apply {
      if (rate != null) putFloat(RATE, rate)
      if (enabled != null) putBoolean(ENABLED, enabled)
    }.apply()
  }
}
