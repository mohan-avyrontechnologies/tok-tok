package com.toktok.alarmringer

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * The part that runs when nothing else is running.
 *
 * This is the whole reason the module exists. A reminder has to ring at a
 * named moment whether or not Tok-Tok is open, backgrounded, killed or
 * freshly rebooted — and in three of those four cases there is no JavaScript
 * runtime to ask. A `BroadcastReceiver` registered in the manifest is woken
 * by the system with the app's process cold, which is the only mechanism on
 * Android that holds that promise.
 *
 * It does as little as possible. A receiver gets about ten seconds before
 * the system considers it hung, and playing a minute of audio is not
 * something to attempt inside one, so the work is handed to a foreground
 * service immediately and this returns.
 */
class AlarmReceiver : BroadcastReceiver() {
  override fun onReceive(context: Context, intent: Intent?) {
    when (intent?.action) {
      AlarmScheduler.ACTION_RING -> ring(context, intent)

      Intent.ACTION_BOOT_COMPLETED,
      Intent.ACTION_LOCKED_BOOT_COMPLETED,
      "android.intent.action.QUICKBOOT_POWERON",
      "com.htc.intent.action.QUICKBOOT_POWERON",
      -> {
        // Alarms do not survive a restart: the AlarmManager table is
        // cleared. Everything this module holds was written down for
        // exactly this moment.
        //
        // Re-arming is idempotent, which matters because some devices send
        // more than one of these actions and a few send them twice.
        AlarmScheduler.rearmAll(context)
      }
    }
  }

  private fun ring(context: Context, intent: Intent) {
    val id = intent.getStringExtra(AlarmScheduler.EXTRA_ID) ?: return

    // Read back rather than carried in the intent. An alarm set a week ago
    // holds a `PendingIntent` built a week ago, and if the reminder's title
    // was edited since then the intent's copy is stale. The store is
    // rewritten on every reschedule, so it is the current one.
    //
    // Absent from the store means it was cancelled and this is a firing that
    // raced the cancellation — ignored, which is the whole point of looking.
    val alarm = AlarmStore.get(context, id) ?: return

    // One-shot. Taken out of the store now rather than when it stops,
    // because the next thing that reads the store should not think this is
    // still pending — and if the service is killed mid-ring, a stale entry
    // would be re-armed on the next boot and ring at a time long past.
    AlarmStore.remove(context, id)

    AlarmRingerService.ring(context, alarm)
  }
}
