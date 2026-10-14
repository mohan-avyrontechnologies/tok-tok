package com.toktok.alarmringer

import android.content.Context
import expo.modules.kotlin.exception.Exceptions
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition

/**
 * What JavaScript can say to the alarm, which is less than it might expect.
 *
 * The division of labour is the thing to understand here. JavaScript decides
 * *which* reminders have alarms and *when* — it is the only side that can
 * talk to the server, and `lib/alarms.ts` already reconciles the two. Native
 * decides everything from the moment one fires: what plays, how long for,
 * what the notification looks like, and what the buttons do. That split is
 * forced rather than chosen, because at the moment an alarm fires there is
 * usually no JavaScript running at all.
 *
 * Which is also why `drainActions` exists and why it is the important call
 * here. Done and Snooze are pressed on a notification, with the app most
 * likely killed; the service writes the press down and this is how the app
 * collects it the next time it runs. Without that drain, both buttons would
 * stop the sound and tell nobody.
 */
class AlarmRingerModule : Module() {
  private val context: Context
    get() = appContext.reactContext ?: throw Exceptions.ReactContextLost()

  override fun definition() = ModuleDefinition {
    Name("AlarmRinger")

    Events("onAlarmState")

    OnCreate {
      // Only useful while this process is alive, which is the minority of
      // the time an alarm might ring. The store is the path that always
      // works; this one exists so that a ring happening with the app open
      // shows on screen immediately instead of on the next foreground.
      AlarmRingerService.onStateChange = { id, state ->
        runCatching {
          sendEvent("onAlarmState", mapOf("reminderId" to id, "state" to state))
        }
      }
    }

    OnDestroy { AlarmRingerService.onStateChange = null }

    // Synchronous: the JavaScript side asks this while deciding which of two
    // scheduling paths to use, before it has anything to schedule, and every
    // input is a local read.
    Function("isAvailable") { true }

    Function("canScheduleExactAlarms") { AlarmScheduler.canScheduleExact(context) }

    /** Which reminder is ringing right now, or null. */
    Function("ringing") { AlarmStore.ringing(context) }

    AsyncFunction("schedule") {
      id: String,
      title: String,
      body: String,
      atMs: Double,
      maxRingMs: Double ->
      // Rejected rather than quietly dropped. A caller asking to schedule
      // something for the past has a clock bug or an off-by-a-timezone, and
      // `AlarmManager` would fire it immediately — an alarm going off the
      // instant somebody saves a reminder, which reads as the app being
      // broken rather than as the caller being wrong.
      val at = atMs.toLong()
      if (at <= System.currentTimeMillis()) {
        throw AlarmInThePast(id)
      }
      AlarmScheduler.schedule(
        context,
        Alarm(
          id = id,
          title = title,
          body = body,
          atMs = at,
          // Bounds-checked again in the service, which is the one that acts
          // on it — this only keeps a nonsense value out of the store.
          maxRingMs = maxRingMs.toLong(),
        ),
      )
    }

    AsyncFunction("cancel") { id: String -> AlarmScheduler.cancel(context, id) }

    AsyncFunction("cancelAll") { AlarmScheduler.cancelAll(context) }

    /**
     * Everything currently armed.
     *
     * The list JavaScript diffs against the server's reminders, which is how
     * a reminder created on another device gets an alarm here and a deleted
     * one loses it.
     */
    AsyncFunction("scheduled") {
      AlarmStore.all(context).map {
        mapOf(
          "reminderId" to it.id,
          "title" to it.title,
          "body" to it.body,
          // Double, because a Long does not survive the bridge: anything
          // past 2^53 would be rounded, and a millisecond timestamp is
          // nowhere near that, but the bridge's number type is a double
          // either way and being explicit beats being surprised.
          "atMs" to it.atMs.toDouble(),
          "maxRingMs" to it.maxRingMs.toDouble(),
        )
      }
    }

    /** Stop whatever is ringing. Used when the app handles it on screen. */
    AsyncFunction("stop") { AlarmRingerService.stop(context) }

    /**
     * Collect and clear what people pressed while nothing was listening.
     *
     * Emptied by reading, so two callers cannot both act on one press and
     * complete the same reminder twice.
     */
    AsyncFunction("drainActions") {
      AlarmStore.drainActions(context).map { (id, outcome, at) ->
        mapOf("reminderId" to id, "outcome" to outcome, "atMs" to at.toDouble())
      }
    }
  }
}

internal class AlarmInThePast(id: String) :
  expo.modules.kotlin.exception.CodedException("Alarm for $id is in the past.")
