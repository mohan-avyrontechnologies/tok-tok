package com.toktok.callcapture

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.MediaRecorder
import kotlin.math.sqrt

/**
 * Answers one question: during a real call, does this phone give an ordinary
 * app anything from the microphone, or silence?
 *
 * ## Why this exists before the feature does
 *
 * Path B records calls from the microphone on speakerphone. Android's
 * concurrent-capture rules say that when two parties want audio, the more
 * privileged one wins and the other receives **silence — not an error**. On
 * some OEM builds telephony claims the microphone for the whole call, which
 * would make Path B a machine for producing forty-minute recordings of
 * nothing. Whether a given handset does this is not documented anywhere; the
 * only way to know is to stand on a call and measure.
 *
 * So this is a measurement, not a feature. It records five seconds of raw
 * PCM while a call is up, reports the peak and RMS amplitude, and ships in
 * the first build — the go/no-go for finishing Path B on these phones.
 *
 * ## Reading the numbers
 *
 * 16-bit PCM peaks at 32767. A phone handing us real audio while somebody
 * speaks at the speakerphone shows peaks in the thousands; electrical noise
 * on a muted path shows under ~50; a hard-silenced source shows exactly 0.
 * The verdict thresholds are deliberately far apart — `silenced` under 300,
 * `alive` over 1000 — and the band between is reported as `quiet`, meaning:
 * speak during the next run, or the far end is very faint on this device.
 *
 * `VOICE_RECOGNITION` as the source because it is what Path B will use: it
 * asks the platform to skip aggressive processing (AGC, noise suppression
 * tuned for near-field speech) that would mangle a far-end voice coming out
 * of the loudspeaker.
 */
object MicProbe {

  data class Result(
    val verdict: String,
    val peak: Int,
    val rms: Double,
    val sampleRate: Int,
    val durationMs: Long,
    val audioMode: Int,
    val speakerphoneOn: Boolean,
  )

  const val SAMPLE_RATE = 16_000

  /**
   * Blocking for ~`durationMs`. The caller runs it off the main thread.
   *
   * Throws [IllegalStateException] with a readable message rather than a
   * coded exception — the module wraps it; this object stays free of expo
   * imports so it can be reasoned about as plain Android.
   */
  @SuppressLint("MissingPermission") // checked by the caller; see the module
  fun run(context: Context, durationMs: Long = 5_000): Result {
    if (!CallIdentity.granted(context, Manifest.permission.RECORD_AUDIO)) {
      throw IllegalStateException("record_audio_not_granted")
    }

    val audioManager = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
    val mode = audioManager.mode
    if (mode != AudioManager.MODE_IN_CALL) {
      // The whole point is measuring *during* a call. A probe run at a desk
      // would report a healthy microphone and prove nothing about the one
      // situation that matters.
      throw IllegalStateException("no_active_call")
    }

    val minBuffer = AudioRecord.getMinBufferSize(
      SAMPLE_RATE,
      AudioFormat.CHANNEL_IN_MONO,
      AudioFormat.ENCODING_PCM_16BIT,
    )
    if (minBuffer <= 0) throw IllegalStateException("audio_record_unsupported")

    val record = AudioRecord(
      MediaRecorder.AudioSource.VOICE_RECOGNITION,
      SAMPLE_RATE,
      AudioFormat.CHANNEL_IN_MONO,
      AudioFormat.ENCODING_PCM_16BIT,
      // Comfortably more than the minimum so a scheduling hiccup drops
      // nothing; still only a quarter-second of audio at 16 kHz mono 16-bit.
      maxOf(minBuffer, SAMPLE_RATE / 2),
    )

    if (record.state != AudioRecord.STATE_INITIALIZED) {
      record.release()
      // Initialisation refused outright — rarer than the silence case, and a
      // harder "no" from the platform.
      throw IllegalStateException("audio_record_refused")
    }

    val buffer = ShortArray(2_048)
    var peak = 0
    var sumSquares = 0.0
    var samples = 0L
    val startedAt = System.currentTimeMillis()

    try {
      record.startRecording()
      if (record.recordingState != AudioRecord.RECORDSTATE_RECORDING) {
        throw IllegalStateException("recording_refused")
      }
      while (System.currentTimeMillis() - startedAt < durationMs) {
        val read = record.read(buffer, 0, buffer.size)
        if (read <= 0) continue
        for (i in 0 until read) {
          val v = buffer[i].toInt()
          val magnitude = if (v < 0) -v else v
          if (magnitude > peak) peak = magnitude
          sumSquares += v.toDouble() * v.toDouble()
        }
        samples += read
      }
    } finally {
      runCatching { record.stop() }
      record.release()
    }

    val rms = if (samples > 0) sqrt(sumSquares / samples) else 0.0
    val verdict = when {
      peak < 300 -> "silenced"
      peak < 1_000 -> "quiet"
      else -> "alive"
    }

    return Result(
      verdict = verdict,
      peak = peak,
      rms = rms,
      sampleRate = SAMPLE_RATE,
      durationMs = System.currentTimeMillis() - startedAt,
      audioMode = mode,
      speakerphoneOn = @Suppress("DEPRECATION") audioManager.isSpeakerphoneOn,
    )
  }
}
