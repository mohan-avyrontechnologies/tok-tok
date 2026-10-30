package com.toktok.callcapture

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioManager
import android.media.MediaRecorder
import android.os.Build
import android.os.Handler
import android.os.Looper
import androidx.core.content.ContextCompat
import expo.modules.kotlin.Promise
import expo.modules.kotlin.exception.CodedException
import expo.modules.kotlin.exception.Exceptions
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition
import java.io.File
import kotlin.concurrent.thread

/**
 * Recording the telephony stream of an active cellular call.
 *
 * ## The one thing that decides everything
 *
 * `MediaRecorder.AudioSource.VOICE_CALL` carries both directions of a call —
 * the far end and the near end, mixed by the modem. It is the only source on
 * Android that does, and opening it requires
 * `android.permission.CAPTURE_AUDIO_OUTPUT`, declared `signature|privileged`.
 *
 * "Privileged" is not a runtime prompt. The package manager grants it only to
 * an application installed into the system image with a matching
 * `privapp-permissions` entry. There is no user-facing switch, no developer
 * option, and no role that confers it — including the default dialer, whose
 * own documentation says the role "must not have any calling capability, and
 * must consist solely of the user interface for calling".
 *
 * So on an ordinary install `checkSelfPermission` answers DENIED, for the
 * life of that install, and this module says so and stops. There is no
 * microphone path underneath it. A recording of a room containing a phone is
 * a different thing from a recording of a call, and returning one while the
 * caller asked for the other would be a falsehood carried by a file name.
 *
 * ## What it does when it is allowed
 *
 * `MediaRecorder` rather than `AudioRecord`: it encodes to AAC in an MPEG-4
 * container itself, which is the `audio/mp4` the upload pipeline already
 * takes, and the alternative is several hundred lines of `MediaCodec` and
 * `MediaMuxer` to arrive at the same file.
 *
 * ## Knowing the call ended
 *
 * `AudioManager.getMode()` reports `MODE_IN_CALL` for the duration of a
 * telephony call and needs no permission at all. Polled once a second rather
 * than read through `TelephonyCallback`, which would mean holding
 * `READ_PHONE_STATE` — a permission worth prompting for only if it buys
 * something, and here it buys a second of latency on a recording that is
 * already finished.
 */
class CallCaptureModule : Module() {
  private val context: Context
    get() = appContext.reactContext ?: throw Exceptions.ReactContextLost()

  private val audioManager: AudioManager
    get() = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager

  private var recorder: MediaRecorder? = null
  private var outputFile: File? = null
  private var startedAt: Long = 0

  private val handler = Handler(Looper.getMainLooper())
  private var callWatch: Runnable? = null

  override fun definition() = ModuleDefinition {
    Name("CallCapture")

    Events("onCallEnded", "onCaptureFailed", "onCallStateChanged")

    // The receiver fires whether or not this process exists; while it does,
    // forward its events to JS. Registered here rather than in the receiver
    // because the receiver cannot know a module instance to talk to — the
    // hub is the one piece of shared mutable state, and it is cleared below
    // so a dead module cannot be invoked.
    OnCreate {
      CallEvents.listener = { event -> sendEvent("onCallStateChanged", event) }
    }

    // Synchronous on purpose. A screen decides whether to offer the control
    // while it renders, and every input is a cheap local read — a permission
    // check and an audio mode.
    Function("getAvailability") {
      availability()
    }

    Function("isRecording") {
      recorder != null
    }

    // What call awareness this install actually has, which is a property of
    // three runtime permissions and degrades a rung per denial. Synchronous
    // for the same reason `getAvailability` is: screens decide what to render
    // from it, and every input is a cheap local read.
    Function("getCallAwareness") {
      val prefs = context.getSharedPreferences(CallStateReceiver.PREFS, Context.MODE_PRIVATE)
      mapOf(
        "phoneState" to CallIdentity.granted(context, Manifest.permission.READ_PHONE_STATE),
        "callLog" to CallIdentity.granted(context, Manifest.permission.READ_CALL_LOG),
        "contacts" to CallIdentity.granted(context, Manifest.permission.READ_CONTACTS),
        "inCall" to isCallActive(),
        "lastCall" to lastCall(prefs),
      )
    }

    // The R1 measurement: on a live call, does the microphone yield audio or
    // silence? Blocking for about five seconds, so it runs on its own thread
    // and resolves a promise — an AsyncFunction body that blocked the module
    // queue for five seconds would stall every other call on this module.
    AsyncFunction("probeMicDuringCall") { promise: Promise ->
      thread(name = "toktok-mic-probe") {
        try {
          val result = MicProbe.run(context)
          promise.resolve(
            mapOf(
              "verdict" to result.verdict,
              "peak" to result.peak,
              "rms" to result.rms,
              "sampleRate" to result.sampleRate,
              "durationMs" to result.durationMs,
              "audioMode" to result.audioMode,
              "speakerphoneOn" to result.speakerphoneOn,
            ),
          )
        } catch (e: IllegalStateException) {
          promise.reject(
            CodedException("ERR_MIC_PROBE", e.message ?: "probe_failed", e),
          )
        } catch (e: Exception) {
          promise.reject(CodedException("ERR_MIC_PROBE", "probe_failed", e))
        }
      }
    }

    AsyncFunction("start") {
      val answer = availability()
      if (answer["available"] != true) {
        // Refused rather than degraded. Every caller of this is asking for
        // the call, and there is nothing else here to give them.
        throw CallCaptureUnavailableException(answer["reason"] as? String ?: "not_privileged")
      }
      beginRecording()
    }

    AsyncFunction("stop") {
      finishRecording()
    }

    OnDestroy {
      CallEvents.listener = null
      stopWatchingTheCall()
      // A recorder left running past the module would hold the telephony
      // source open for the life of the process.
      runCatching { recorder?.stop() }
      runCatching { recorder?.release() }
      recorder = null
    }
  }

  // -- can we -------------------------------------------------------------

  /**
   * Returned as a map rather than a `Record`.
   *
   * Records are the documented shape for arguments *into* a module and every
   * example in the installed SDK uses them that way. Nothing here needs them
   * to work as a return value as well, and a map is what the other function
   * on this module already hands back — so this is one fewer thing that can
   * turn out not to be supported on the first build.
   */
  private fun availability(): Map<String, Any> {
    val privileged = ContextCompat.checkSelfPermission(
      context,
      Manifest.permission.CAPTURE_AUDIO_OUTPUT,
    ) == PackageManager.PERMISSION_GRANTED

    // Asked first and reported first, because it is the permanent answer and
    // the one that decides whether a screen should offer this at all. A
    // device that will never be able to do this should not be told to get on
    // a call and try again.
    if (!privileged) {
      return verdict(available = false, reason = "not_privileged", everPossible = false)
    }

    if (recorder != null) {
      return verdict(available = false, reason = "busy", everPossible = true)
    }

    if (!isCallActive()) {
      return verdict(available = false, reason = "no_active_call", everPossible = true)
    }

    return verdict(available = true, reason = "ok", everPossible = true)
  }

  private fun verdict(available: Boolean, reason: String, everPossible: Boolean) =
    mapOf("available" to available, "reason" to reason, "everPossible" to everPossible)

  /**
   * The most recent completed call, as the receiver recorded it, or null.
   *
   * Written by `CallStateReceiver` with `FIELD_SEPARATOR` between six fields;
   * parsed with the same constant. A malformed value — an old app version, a
   * cleared field — reads as null rather than as a crash in a getter.
   */
  private fun lastCall(prefs: android.content.SharedPreferences): Map<String, Any>? {
    val raw = prefs.getString(CallStateReceiver.KEY_LAST_CALL, null) ?: return null
    val parts = raw.split(CallStateReceiver.FIELD_SEPARATOR)
    if (parts.size != 6) return null
    return mapOf(
      "number" to parts[0],
      "name" to parts[1],
      "direction" to parts[2],
      "startedAt" to (parts[3].toLongOrNull() ?: 0L),
      "endedAt" to (parts[4].toLongOrNull() ?: 0L),
      "durationMs" to (parts[5].toLongOrNull() ?: 0L),
    )
  }

  /**
   * Whether a telephony call is up.
   *
   * `MODE_IN_CALL` is telephony specifically. `MODE_IN_COMMUNICATION`, which
   * is deliberately not accepted here, is what VoIP apps set — and a VoIP
   * call is not something `VOICE_CALL` can capture, so treating it as an
   * active call would offer a recording that would come back empty.
   */
  private fun isCallActive(): Boolean = audioManager.mode == AudioManager.MODE_IN_CALL

  // -- doing it -----------------------------------------------------------

  private fun beginRecording() {
    val target = File(context.cacheDir, "call-${System.currentTimeMillis()}.m4a")

    val created = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
      MediaRecorder(context)
    } else {
      @Suppress("DEPRECATION")
      MediaRecorder()
    }

    try {
      created.setAudioSource(MediaRecorder.AudioSource.VOICE_CALL)
      created.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
      created.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
      // Telephony is narrowband. Recording it at 44.1 kHz stereo would make a
      // file four times the size carrying no more of the conversation, and
      // the size limit upstream is a limit on how long a call can be.
      created.setAudioSamplingRate(16_000)
      created.setAudioChannels(1)
      created.setAudioEncodingBitRate(64_000)
      created.setOutputFile(target.absolutePath)
      // The recorder can die mid-call — the modem drops the source, or the
      // platform reclaims it. Without this the capture stops and the app goes
      // on showing a running timer over a file that stopped growing.
      created.setOnErrorListener { _, what, _ ->
        sendEvent(
          "onCaptureFailed",
          mapOf("reason" to "recorder_error", "message" to "Recording stopped unexpectedly ($what)."),
        )
      }
      created.prepare()
      created.start()
    } catch (e: Exception) {
      runCatching { created.release() }
      target.delete()
      // The permission was held and the platform still refused. Some OEM
      // builds compile the source out entirely, which is a different answer
      // from "you are not privileged" and deserves a different sentence.
      throw CallCaptureUnavailableException("source_unavailable", e)
    }

    recorder = created
    outputFile = target
    startedAt = System.currentTimeMillis()

    CallCaptureService.start(context)
    watchForTheCallEnding()
  }

  private fun finishRecording(): Map<String, Any> {
    val active = recorder ?: throw NotRecordingException()
    val file = outputFile ?: throw NotRecordingException()

    stopWatchingTheCall()
    val duration = System.currentTimeMillis() - startedAt

    try {
      active.stop()
    } catch (e: IllegalStateException) {
      // `stop` throws when nothing was ever written — a call that ended in
      // the same instant recording began. The file is unusable, and saying so
      // beats handing back an empty container that fails upstream instead.
      runCatching { active.release() }
      cleanUp()
      throw EmptyRecordingException(e)
    } finally {
      runCatching { active.release() }
      recorder = null
      CallCaptureService.stop(context)
    }

    outputFile = null
    return mapOf(
      "uri" to "file://${file.absolutePath}",
      "durationMs" to duration,
      "mimeType" to "audio/mp4",
    )
  }

  private fun cleanUp() {
    outputFile?.delete()
    outputFile = null
    recorder = null
    CallCaptureService.stop(context)
  }

  // -- the call ending on its own -----------------------------------------

  /**
   * A call recording usually ends because the call did, not because anybody
   * pressed stop. Polled rather than pushed — see the class comment.
   */
  private fun watchForTheCallEnding() {
    stopWatchingTheCall()
    val watch = object : Runnable {
      override fun run() {
        if (recorder == null) return
        if (!isCallActive()) {
          sendEvent("onCallEnded", mapOf("durationMs" to System.currentTimeMillis() - startedAt))
          return
        }
        handler.postDelayed(this, 1_000)
      }
    }
    callWatch = watch
    handler.postDelayed(watch, 1_000)
  }

  private fun stopWatchingTheCall() {
    callWatch?.let { handler.removeCallbacks(it) }
    callWatch = null
  }
}

class CallCaptureUnavailableException(reason: String, cause: Throwable? = null) :
  CodedException("ERR_CALL_CAPTURE_UNAVAILABLE", "Call capture is unavailable: $reason", cause)

class NotRecordingException :
  CodedException("ERR_NOT_RECORDING", "Nothing is being recorded.", null)

class EmptyRecordingException(cause: Throwable?) :
  CodedException("ERR_EMPTY_RECORDING", "That call ended before anything was recorded.", cause)
