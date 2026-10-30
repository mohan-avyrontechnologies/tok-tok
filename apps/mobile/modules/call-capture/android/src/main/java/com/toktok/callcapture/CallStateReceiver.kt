package com.toktok.callcapture

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.telephony.TelephonyManager

/**
 * Knows when a cellular call connects and ends, even when the app is dead.
 *
 * Manifest-registered, which is the whole point: `TelephonyCallback` needs a
 * living process to register from, and the moments this feature cares about —
 * a call connecting so the record prompt can appear, a call ending so the
 * native recorder's file can be imported — mostly happen while Tok-Tok is not
 * running. A manifest receiver is woken by the platform for each state
 * change.
 *
 * ## The state machine, and why it lives in SharedPreferences
 *
 * Each broadcast may arrive in a freshly created process, so nothing can be
 * kept in memory between them. The previous state is persisted and the
 * transition is computed against it:
 *
 *     RINGING  -> OFFHOOK   an incoming call connected
 *     IDLE     -> OFFHOOK   an outgoing call started dialling (Android has no
 *                           separate "answered" state for outgoing; OFFHOOK
 *                           covers dialling and talking both, so "connected"
 *                           here means "off the hook", and the duration below
 *                           includes ring time for outgoing calls)
 *     OFFHOOK  -> IDLE      the call ended
 *     RINGING  -> IDLE      missed or rejected — reported as ended with no
 *                           connect, which callers must tolerate
 *
 * Dual-SIM devices fire the broadcast once per subscription, and some OEMs
 * repeat it. Same-state repeats are dropped before anything else happens.
 *
 * ## Who the call is with
 *
 * Incoming: the number rides on the RINGING broadcast as
 * `EXTRA_INCOMING_NUMBER` — delivered only when the app holds
 * `READ_CALL_LOG`. (Since Android 9 the extra is simply absent without it;
 * there is no error to catch.)
 *
 * Outgoing: there is no modern broadcast that carries the dialled number —
 * `PROCESS_OUTGOING_CALLS` is deprecated and Play-hostile — so the number is
 * resolved *after* the call, from the call log's newest entry. That is also
 * run for incoming calls, because the log is more reliable than the extra and
 * carries the duration the telephony stack measured. The consequence worth
 * stating: an outgoing call's identity is known at the end, not during, so a
 * mid-call prompt for an outgoing call cannot name the other person.
 *
 * ## Where the result goes
 *
 * Two places, because the app may or may not be alive:
 *
 *  - `CallEvents` — an in-process hub. When the module is instantiated it
 *    registers itself there and forwards to JS as events.
 *  - `last_call` in the preferences file — the durable copy, read by
 *    `getCallAwareness()` on the next launch and by the Path A importer.
 */
class CallStateReceiver : BroadcastReceiver() {

  override fun onReceive(context: Context, intent: Intent) {
    if (intent.action != TelephonyManager.ACTION_PHONE_STATE_CHANGED) return

    val state = intent.getStringExtra(TelephonyManager.EXTRA_STATE) ?: return
    val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
    val previous = prefs.getString(KEY_STATE, STATE_IDLE) ?: STATE_IDLE

    // Dual-SIM and OEM repeats: the same state arriving again is not a
    // transition and must not restart timers or re-fire prompts.
    if (state == previous) {
      maybeStashNumber(intent, prefs)
      return
    }

    val now = System.currentTimeMillis()

    when (state) {
      TelephonyManager.EXTRA_STATE_RINGING -> {
        prefs.edit()
          .putString(KEY_STATE, STATE_RINGING)
          .putString(KEY_DIRECTION, "incoming")
          .putLong(KEY_RANG_AT, now)
          .remove(KEY_NUMBER)
          .apply()
        maybeStashNumber(intent, prefs)
      }

      TelephonyManager.EXTRA_STATE_OFFHOOK -> {
        val direction = if (previous == STATE_RINGING) "incoming" else "outgoing"
        prefs.edit()
          .putString(KEY_STATE, STATE_OFFHOOK)
          .putString(KEY_DIRECTION, direction)
          .putLong(KEY_STARTED_AT, now)
          .apply()

        val identity = CallIdentity.resolve(context, prefs.getString(KEY_NUMBER, null))
        CallEvents.emit(
          mapOf(
            "phase" to "connected",
            "direction" to direction,
            "number" to (identity.number ?: ""),
            "name" to (identity.name ?: ""),
            "startedAt" to now,
          ),
        )
      }

      TelephonyManager.EXTRA_STATE_IDLE -> {
        val wasOffhook = previous == STATE_OFFHOOK
        val startedAt = prefs.getLong(KEY_STARTED_AT, 0L)
        prefs.edit()
          .putString(KEY_STATE, STATE_IDLE)
          .remove(KEY_STARTED_AT)
          .remove(KEY_RANG_AT)
          .apply()

        if (!wasOffhook) {
          // RINGING -> IDLE: missed or rejected. Said once so a listener can
          // clear any prompt it raised, then nothing else — there is no
          // recording to import from a call that never connected.
          CallEvents.emit(mapOf("phase" to "missed"))
          return
        }

        // The call log is written by telephony a beat after IDLE, and a query
        // fired immediately races it. `goAsync` buys the receiver up to ten
        // seconds; 800 ms is comfortably inside both windows.
        val pending = goAsync()
        Handler(Looper.getMainLooper()).postDelayed({
          try {
            val fromLog = CallIdentity.lastCallFromLog(context, startedAt)
            val number = fromLog?.number ?: prefs.getString(KEY_NUMBER, null)
            val identity = CallIdentity.resolve(context, number)
            val endedAt = System.currentTimeMillis()
            val durationMs = fromLog?.durationMs
              ?: if (startedAt > 0) endedAt - startedAt else 0L

            val record = mapOf(
              "phase" to "ended",
              "direction" to (prefs.getString(KEY_DIRECTION, null) ?: ""),
              "number" to (identity.number ?: ""),
              "name" to (identity.name ?: ""),
              "startedAt" to startedAt,
              "endedAt" to endedAt,
              "durationMs" to durationMs,
            )

            // The durable copy, for a process that was not alive to hear the
            // event. One call only — the Path A importer runs promptly, and a
            // history belongs in the call log, which already keeps one.
            prefs.edit()
              .putString(
                KEY_LAST_CALL,
                // Hand-rolled rather than a JSON library: five known-safe
                // fields, and the module reads it back with the same code.
                listOf(
                  identity.number ?: "",
                  identity.name ?: "",
                  prefs.getString(KEY_DIRECTION, null) ?: "",
                  startedAt.toString(),
                  endedAt.toString(),
                  durationMs.toString(),
                ).joinToString(FIELD_SEPARATOR),
              )
              .remove(KEY_NUMBER)
              .remove(KEY_DIRECTION)
              .apply()

            CallEvents.emit(record)
          } finally {
            pending.finish()
          }
        }, 800)
      }
    }
  }

  /**
   * The incoming number, when the platform deigned to include it.
   *
   * It rides the RINGING broadcast (and a duplicate broadcast on some
   * versions), and only when `READ_CALL_LOG` is granted — absent otherwise,
   * not an error. Stashed so the OFFHOOK transition can name the caller.
   */
  private fun maybeStashNumber(intent: Intent, prefs: android.content.SharedPreferences) {
    @Suppress("DEPRECATION")
    val number = intent.getStringExtra(TelephonyManager.EXTRA_INCOMING_NUMBER)
    if (!number.isNullOrBlank()) {
      prefs.edit().putString(KEY_NUMBER, number).apply()
    }
  }

  companion object {
    const val PREFS = "toktok.call-awareness"
    const val KEY_STATE = "state"
    const val KEY_DIRECTION = "direction"
    const val KEY_NUMBER = "number"
    const val KEY_STARTED_AT = "started_at"
    const val KEY_RANG_AT = "rang_at"
    const val KEY_LAST_CALL = "last_call"

    /**
     * A separator that cannot appear in a phone number or a display name in
     * practice, chosen over JSON to keep the receiver dependency-free. Unit
     * separator, the ASCII character built for exactly this.
     */
    const val FIELD_SEPARATOR = "\u001F"

    const val STATE_IDLE = "idle"
    const val STATE_RINGING = "ringing"
    const val STATE_OFFHOOK = "offhook"
  }
}

/**
 * The in-process half of call awareness.
 *
 * The receiver always emits here; the module subscribes while it exists and
 * forwards to JS. When the app is dead there is no subscriber, which is fine:
 * the durable copy in preferences carries what the next launch needs.
 */
object CallEvents {
  @Volatile
  var listener: ((Map<String, Any>) -> Unit)? = null

  fun emit(event: Map<String, Any>) {
    listener?.invoke(event)
  }
}
