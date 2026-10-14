package com.toktok.alarmringer

import android.content.Context
import android.content.SharedPreferences
import android.os.Build
import org.json.JSONArray
import org.json.JSONObject

/**
 * One scheduled alarm, as this module needs to re-create it.
 *
 * The title and body are carried rather than looked up because the thing
 * that reads them back may be running before anything else is: a receiver on
 * BOOT_COMPLETED has no server, no session and no database, and an alarm that
 * cannot name itself is a notification reading "Reminder".
 */
internal data class Alarm(
  val id: String,
  val title: String,
  val body: String,
  val atMs: Long,
  /**
   * How long it rings before giving up, in milliseconds.
   *
   * Carried per alarm rather than read from a constant when it fires, for the
   * same reason the title is: the service starts in a process with no
   * JavaScript, so whatever the person chose on the settings screen has to
   * have been written down at scheduling time. See `ringMinutes` in
   * `lib/playback.ts`.
   */
  val maxRingMs: Long,
)

/**
 * Where the alarms live between being set and going off.
 *
 * `AlarmManager` is not storage. Its table is cleared on reboot and
 * `cancelAll` has no way to enumerate what an app has registered, so the only
 * way to re-arm after a restart — or to answer "what is scheduled?" — is to
 * have written it down.
 *
 * ## Device-protected storage, deliberately
 *
 * The obvious choice is ordinary `getSharedPreferences`, and it would be
 * wrong here. Ordinary preferences live in credential-encrypted storage,
 * which does not exist until the person has unlocked the phone *once* since
 * it booted. A receiver running on `LOCKED_BOOT_COMPLETED` — before the first
 * unlock, which is exactly the window where a phone has rebooted overnight
 * and nobody has touched it — would read an empty file and re-arm nothing.
 * The symptom is a reminder that silently stops existing because the phone
 * restarted while its owner was asleep, which is the one night it mattered.
 *
 * Device-protected storage is readable from boot. The cost is that it is not
 * encrypted with the user's credential, so nothing sensitive goes in it: an
 * id, a time, and the reminder's own title — which the lock screen is about
 * to display anyway.
 */
internal object AlarmStore {
  private const val NAME = "toktok.alarm-ringer"
  private const val ALARMS = "alarms"
  private const val RINGING = "ringing"
  private const val ACTIONS = "actions"

  /** See `pushAction`: a queue nobody may have read for months. */
  private const val MAX_ACTIONS = 50

  /**
   * The cap for an alarm stored before the duration was configurable.
   *
   * Five minutes, which is what it always was, so an upgrade changes nothing
   * for an alarm already armed.
   */
  const val DEFAULT_MAX_RING_MS = 5 * 60 * 1_000L

  private fun prefs(context: Context): SharedPreferences {
    val storage =
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
        context.createDeviceProtectedStorageContext()
      } else {
        // Before N there is no separate credential-encrypted store, so the
        // ordinary one is already readable at boot.
        context
      }
    return storage.getSharedPreferences(NAME, Context.MODE_PRIVATE)
  }

  fun put(context: Context, alarm: Alarm) {
    val all = read(context)
    all.put(
      alarm.id,
      JSONObject().apply {
        put("title", alarm.title)
        put("body", alarm.body)
        put("atMs", alarm.atMs)
        put("maxRingMs", alarm.maxRingMs)
      },
    )
    write(context, all)
  }

  fun remove(context: Context, id: String) {
    val all = read(context)
    if (!all.has(id)) return
    all.remove(id)
    write(context, all)
  }

  fun clear(context: Context) {
    write(context, JSONObject())
  }

  fun get(context: Context, id: String): Alarm? = all(context).firstOrNull { it.id == id }

  fun all(context: Context): List<Alarm> {
    val all = read(context)
    return all.keys().asSequence().mapNotNull { id ->
      val entry = all.optJSONObject(id) ?: return@mapNotNull null
      val at = entry.optLong("atMs", 0L)
      if (at <= 0L) return@mapNotNull null
      Alarm(
        id = id,
        title = entry.optString("title", "Reminder"),
        body = entry.optString("body", ""),
        atMs = at,
        // Absent for an alarm written by a build before this was a setting.
        // The old fixed cap is the right answer for it.
        maxRingMs = entry.optLong("maxRingMs", DEFAULT_MAX_RING_MS),
      )
    }.toList()
  }

  /**
   * Which reminder is ringing, if any.
   *
   * Written by the service and read by the JavaScript side when it next
   * runs, which may be minutes later — somebody pressed Done on the
   * notification while the app was killed, and the app wants to know what
   * happened as soon as it is opened. Kept here rather than in memory for
   * exactly that reason: the process that knew is gone.
   */
  fun setRinging(context: Context, id: String?) {
    prefs(context).edit().apply {
      if (id == null) remove(RINGING) else putString(RINGING, id)
    }.apply()
  }

  fun ringing(context: Context): String? = prefs(context).getString(RINGING, null)

  /**
   * Record that somebody dealt with an alarm, for JavaScript to act on later.
   *
   * This is the queue that makes Done and Snooze mean anything. Both buttons
   * are pressed on a notification, which usually means the app is killed —
   * there is no runtime to call the API, no session to call it with, and
   * quite possibly no network. The press is written here, the service dies,
   * and the next time the app runs it drains this and tells the server.
   *
   * Appended rather than replaced: two reminders can be dealt with before
   * the app is next opened, and the second must not erase the first.
   *
   * Capped, because this is the one structure in the module that grows
   * without anybody reading it. An app left uninstalled-but-present for
   * months should not accumulate an unbounded list, and the oldest entries
   * are the least worth keeping — the reminder has long since been seen in
   * the list by other means.
   */
  fun pushAction(context: Context, id: String, outcome: String) {
    val queue = readActions(context)
    queue.put(
      JSONObject().apply {
        put("reminderId", id)
        put("outcome", outcome)
        put("atMs", System.currentTimeMillis())
      },
    )
    val trimmed =
      if (queue.length() <= MAX_ACTIONS) {
        queue
      } else {
        JSONArray().also { kept ->
          for (i in (queue.length() - MAX_ACTIONS) until queue.length()) {
            kept.put(queue.get(i))
          }
        }
      }
    prefs(context).edit().putString(ACTIONS, trimmed.toString()).apply()
  }

  /**
   * Take everything in the queue, emptying it.
   *
   * Drained in one step rather than read-then-clear so a second caller
   * cannot pick up the same action and complete a reminder twice. Returned
   * as triples of (id, outcome, when).
   */
  fun drainActions(context: Context): List<Triple<String, String, Long>> {
    val queue = readActions(context)
    prefs(context).edit().remove(ACTIONS).apply()
    return (0 until queue.length()).mapNotNull { i ->
      val entry = queue.optJSONObject(i) ?: return@mapNotNull null
      val id = entry.optString("reminderId").takeIf { it.isNotEmpty() } ?: return@mapNotNull null
      val outcome = entry.optString("outcome").takeIf { it.isNotEmpty() } ?: return@mapNotNull null
      Triple(id, outcome, entry.optLong("atMs", 0L))
    }
  }

  private fun readActions(context: Context): JSONArray {
    val raw = prefs(context).getString(ACTIONS, null) ?: return JSONArray()
    return try {
      JSONArray(raw)
    } catch (_: Exception) {
      JSONArray()
    }
  }

  private fun read(context: Context): JSONObject {
    val raw = prefs(context).getString(ALARMS, null) ?: return JSONObject()
    return try {
      JSONObject(raw)
    } catch (_: Exception) {
      // Corrupt, which should not happen and is not worth taking the alarm
      // path down for. Starting empty loses the schedule until the app next
      // syncs it, which it does on every launch and foreground.
      JSONObject()
    }
  }

  private fun write(context: Context, all: JSONObject) {
    prefs(context).edit().putString(ALARMS, all.toString()).apply()
  }
}
