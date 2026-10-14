package com.toktok.alarmringer

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build

/**
 * Arming and disarming the thing that wakes the phone up.
 *
 * Shared by the module (which schedules what JavaScript asks for) and the
 * receiver (which re-arms everything after a reboot), so the two cannot
 * disagree about what an alarm's intent looks like — and they must agree
 * exactly, because that intent *is* the identity by which an alarm is later
 * cancelled.
 */
internal object AlarmScheduler {
  const val ACTION_RING = "com.toktok.alarmringer.RING"
  const val EXTRA_ID = "reminderId"

  private val manager: (Context) -> AlarmManager = { context ->
    context.getSystemService(Context.ALARM_SERVICE) as AlarmManager
  }

  /**
   * Whether this phone will honour an exact alarm.
   *
   * Worth asking rather than assuming, because the failure is silent: when
   * the answer is no, `AlarmManager` accepts the request and downgrades it
   * to an inexact one, which under Doze means "whenever the system feels
   * like it" and in practice means when the screen next comes on. The alarm
   * is listed as scheduled and simply rings late, or not at all.
   *
   * `USE_EXACT_ALARM` is declared in this module's manifest and is granted
   * at install, so on a normal build this is true. It can still be false:
   * the Play Store restricts that permission to alarm and calendar apps, so
   * a future published build may have to fall back to
   * `SCHEDULE_EXACT_ALARM`, which Android 14 and 15 deny by default.
   */
  fun canScheduleExact(context: Context): Boolean {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) return true
    return manager(context).canScheduleExactAlarms()
  }

  fun schedule(context: Context, alarm: Alarm) {
    AlarmStore.put(context, alarm)
    arm(context, alarm)
  }

  /**
   * Put an alarm into `AlarmManager` without touching the store.
   *
   * Separate from `schedule` for the boot path, which is re-arming things
   * that are already written down and must not rewrite them.
   */
  fun arm(context: Context, alarm: Alarm) {
    val operation = operation(context, alarm.id)
    val am = manager(context)

    if (canScheduleExact(context)) {
      // `setAlarmClock`, not `setExactAndAllowWhileIdle`, and the difference
      // is visible to the person: this is the API Android treats as a real
      // alarm clock. It is exempt from Doze without qualification, it is
      // never batched, and it puts the alarm icon in the status bar — which
      // is the one piece of feedback that tells somebody their reminder is
      // actually set. `setExactAndAllowWhileIdle` is also exempt but is
      // rate-limited to roughly one firing per app per nine minutes, which
      // for several reminders in a morning is a quiet failure.
      //
      // `showIntent` is what the status bar icon opens. It goes to the app
      // rather than to the alarm, because somebody tapping it wants to see
      // the reminder, not to trigger it.
      am.setAlarmClock(AlarmManager.AlarmClockInfo(alarm.atMs, showIntent(context)), operation)
    } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
      // The degraded path, taken only when exact alarms are denied. Still
      // the best of what is left: `AndIdle` means Doze will not defer it,
      // even though the rate limit applies.
      am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, alarm.atMs, operation)
    } else {
      am.setExact(AlarmManager.RTC_WAKEUP, alarm.atMs, operation)
    }
  }

  fun cancel(context: Context, id: String) {
    manager(context).cancel(operation(context, id))
    AlarmStore.remove(context, id)
  }

  fun cancelAll(context: Context) {
    val am = manager(context)
    for (alarm in AlarmStore.all(context)) {
      am.cancel(operation(context, alarm.id))
    }
    AlarmStore.clear(context)
  }

  /** Re-arm everything in the store. The boot path, and nothing else. */
  fun rearmAll(context: Context) {
    val now = System.currentTimeMillis()
    for (alarm in AlarmStore.all(context)) {
      if (alarm.atMs <= now) {
        // Due while the phone was off. Deliberately not rung now: the
        // notification would arrive at an hour nobody chose, and the
        // reminder is still in the list for the app to show. Dropped from
        // the store so it does not sit there for ever.
        AlarmStore.remove(context, alarm.id)
        continue
      }
      arm(context, alarm)
    }
  }

  /**
   * The intent that identifies one alarm.
   *
   * The reminder id goes in the *data* URI and not only in an extra, because
   * `PendingIntent` compares intents with `filterEquals`, which ignores
   * extras entirely. Two alarms distinguished only by an extra would be the
   * same `PendingIntent`: scheduling the second would silently replace the
   * first, and cancelling either would cancel both.
   */
  private fun operation(context: Context, id: String): PendingIntent {
    val intent =
      Intent(context, AlarmReceiver::class.java).apply {
        action = ACTION_RING
        data = Uri.parse("toktok-alarm://ring/$id")
        putExtra(EXTRA_ID, id)
      }
    return PendingIntent.getBroadcast(
      context,
      0,
      intent,
      PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )
  }

  /** Where the status bar's alarm icon leads: the app, not the alarm. */
  private fun showIntent(context: Context): PendingIntent {
    val launch =
      context.packageManager.getLaunchIntentForPackage(context.packageName)
        ?: Intent(Intent.ACTION_MAIN)
    return PendingIntent.getActivity(
      context,
      0,
      launch,
      PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )
  }
}
