package com.toktok.callcapture

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.net.Uri
import android.provider.CallLog
import android.provider.ContactsContract
import androidx.core.content.ContextCompat

/**
 * Who a phone number belongs to, and what the call log says about a call.
 *
 * Every function here degrades to "less information" rather than failing:
 * a denied permission returns nulls, never throws. The caller ladder is
 *
 *     number + name     READ_CALL_LOG and READ_CONTACTS both granted
 *     number only       READ_CALL_LOG granted
 *     nothing           neither — the recording is still made, unlabelled
 *
 * and the UI's job is to render whichever rung was reached, not to apologise
 * for the ladder.
 */
object CallIdentity {

  data class Identity(val number: String?, val name: String?)

  data class LoggedCall(val number: String?, val durationMs: Long?)

  /** Number → display name, when contacts may be read. */
  fun resolve(context: Context, number: String?): Identity {
    if (number.isNullOrBlank()) return Identity(null, null)
    if (!granted(context, Manifest.permission.READ_CONTACTS)) return Identity(number, null)

    // PhoneLookup is the API built for exactly this: it normalises both
    // sides, so "+91 98765 43210" matches "9876543210" stored years ago.
    val uri = Uri.withAppendedPath(
      ContactsContract.PhoneLookup.CONTENT_FILTER_URI,
      Uri.encode(number),
    )
    return try {
      context.contentResolver.query(
        uri,
        arrayOf(ContactsContract.PhoneLookup.DISPLAY_NAME),
        null,
        null,
        null,
      )?.use { cursor ->
        if (cursor.moveToFirst()) Identity(number, cursor.getString(0)) else Identity(number, null)
      } ?: Identity(number, null)
    } catch (_: Exception) {
      // A provider hiccup is not worth more than the unlabelled number.
      Identity(number, null)
    }
  }

  /**
   * The newest call-log entry at or after `notBefore`, or null.
   *
   * This is how an *outgoing* call gets a number at all — no modern broadcast
   * carries it — and it is preferred for incoming too, because the log's
   * `DURATION` is the talk time telephony measured, where our own timestamps
   * include dialling and ringing.
   *
   * `notBefore` guards against reading a stale entry when the log write lost
   * the race despite the delay the receiver already waits: better no number
   * than last week's number on today's call.
   */
  fun lastCallFromLog(context: Context, notBefore: Long): LoggedCall? {
    if (!granted(context, Manifest.permission.READ_CALL_LOG)) return null
    return try {
      context.contentResolver.query(
        CallLog.Calls.CONTENT_URI,
        arrayOf(CallLog.Calls.NUMBER, CallLog.Calls.DATE, CallLog.Calls.DURATION),
        null,
        null,
        "${CallLog.Calls.DATE} DESC",
      )?.use { cursor ->
        if (!cursor.moveToFirst()) return null
        val date = cursor.getLong(1)
        // The log stamps the call's start. Allow a minute of skew for the
        // OFFHOOK timestamp being taken after dialling began.
        if (notBefore > 0 && date < notBefore - 60_000) return null
        LoggedCall(
          number = cursor.getString(0),
          durationMs = cursor.getLong(2) * 1_000,
        )
      }
    } catch (_: Exception) {
      null
    }
  }

  fun granted(context: Context, permission: String): Boolean =
    ContextCompat.checkSelfPermission(context, permission) == PackageManager.PERMISSION_GRANTED
}
