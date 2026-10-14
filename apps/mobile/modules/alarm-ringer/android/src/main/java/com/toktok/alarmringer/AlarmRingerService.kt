package com.toktok.alarmringer

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.ServiceInfo
import android.media.AudioAttributes
import android.media.MediaPlayer
import android.media.RingtoneManager
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat

/**
 * The thing that actually rings, and the only thing that can stop it.
 *
 * ## Why this exists rather than a notification sound
 *
 * A notification channel's sound is played by the system. The app is never
 * handed a reference to that player, so it cannot be stopped: cancelling the
 * notification does not stop it, `dismissNotification` does not stop it, and
 * a channel's settings are frozen at creation so it cannot even be silenced
 * afterwards. Whatever length the file is, that is how long the phone makes
 * noise — and "Done" stopping the alarm is the single thing people expect of
 * an alarm above all others.
 *
 * So the sound moves into this process. The channel this service posts on is
 * silent on purpose, and the `MediaPlayer` below is the sound. That buys
 * three things the channel could not give: it loops until somebody deals
 * with it rather than running out, it stops on the same millisecond as the
 * button, and it stops when the screen locks.
 *
 * ## Why a foreground service and not just the receiver
 *
 * A `BroadcastReceiver` has about ten seconds before the system treats it as
 * hung, and this needs minutes. A foreground service is the only way to hold
 * audio with no UI on screen, and from API 34 it has to declare a type —
 * `mediaPlayback`, because Android has no type for an alarm and this is
 * literally playing audio.
 *
 * ## What stops it
 *
 * Four things, and they all land in `finish`: Done, Snooze, the screen going
 * off, and a cap. The cap is not a detail — an alarm looping for ever is a
 * phone nobody can rescue from a locked drawer — and it is the person's own
 * setting, arriving in the ring intent because there is no JavaScript running
 * here to ask. When it runs out the alarm gives up and leaves the
 * notification behind as the only record that it rang.
 */
class AlarmRingerService : Service() {
  private var player: MediaPlayer? = null
  private var vibrator: Vibrator? = null
  private var wakeLock: PowerManager.WakeLock? = null
  private var ringingId: String? = null

  /**
   * The ringing alarm's own words, kept because the store no longer has them.
   *
   * `AlarmReceiver` deletes an alarm from the store the moment it fires, so
   * that a service killed mid-ring cannot leave an entry behind to be
   * re-armed at a time long past. Snooze then needs the title back to
   * schedule the next one, and reading it from the store would read null and
   * re-ring as "Reminder".
   */
  private var ringingTitle: String = "Reminder"
  private var ringingBody: String = ""
  private var snoozeMinutes: Int = DEFAULT_SNOOZE_MINUTES

  /**
   * How long this alarm rings before giving up.
   *
   * Per ring rather than a constant, because it is the person's setting and
   * it arrives in the intent — the service has no way to ask JavaScript what
   * they chose, since there is usually none running when it starts.
   */
  private var maxRingMs: Long = AlarmStore.DEFAULT_MAX_RING_MS

  private val handler = Handler(Looper.getMainLooper())
  private var giveUp: Runnable? = null

  /**
   * Stops the alarm when the screen goes off, which is what the power button
   * does on every alarm clock anybody has used.
   *
   * Registered here at runtime rather than in the manifest because
   * `ACTION_SCREEN_OFF` cannot be declared there at all — the system refuses
   * to deliver it to manifest receivers, precisely so that every app on the
   * phone is not woken each time somebody pockets it. A receiver registered
   * by a running service is the only way to hear it, which happens to be
   * exactly the lifetime this one should have.
   */
  private val screenOff =
    object : BroadcastReceiver() {
      override fun onReceive(context: Context?, intent: Intent?) {
        if (intent?.action != Intent.ACTION_SCREEN_OFF) return
        // Deliberately not "done". Pressing the power button silences an
        // alarm; it does not complete the task somebody was reminded of.
        // Recording it as done here would quietly tick off the one reminder
        // they were least awake for.
        finish(Outcome.DISMISSED)
      }
    }

  override fun onBind(intent: Intent?): IBinder? = null

  override fun onCreate() {
    super.onCreate()
    // Through `ContextCompat` rather than `registerReceiver` directly: from
    // API 34 a receiver registered at runtime must say whether it is
    // exported, and this one must not be — nothing outside the app has any
    // business telling it the screen went off.
    ContextCompat.registerReceiver(
      this,
      screenOff,
      IntentFilter(Intent.ACTION_SCREEN_OFF),
      ContextCompat.RECEIVER_NOT_EXPORTED,
    )
  }

  override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
    when (intent?.action) {
      ACTION_RING -> begin(intent)
      ACTION_DONE -> finish(Outcome.DONE)
      ACTION_SNOOZE -> finish(Outcome.SNOOZED)
      ACTION_STOP -> finish(Outcome.STOPPED)
      // Started with nothing to do — a restart the system decided on, or a
      // stop that raced the start. Not sticky, so this is rare; ending is
      // the only safe answer because there is no alarm to resume.
      else -> stopSelf()
    }

    // Never sticky. If this process died the player died with it, and a
    // service restarted by the system would hold a notification about an
    // alarm that is not sounding — the one failure worse than silence,
    // because it looks handled.
    return START_NOT_STICKY
  }

  private fun begin(intent: Intent) {
    val id = intent.getStringExtra(EXTRA_ID) ?: return stopSelf()
    val title = intent.getStringExtra(EXTRA_TITLE)?.takeIf { it.isNotBlank() } ?: "Reminder"
    val body = intent.getStringExtra(EXTRA_BODY).orEmpty()
    snoozeMinutes = intent.getIntExtra(EXTRA_SNOOZE_MINUTES, DEFAULT_SNOOZE_MINUTES)
    // Clamped, not trusted. A zero would be an alarm that stops before the
    // first beep finishes and would read as the ringer being broken; an hour
    // would be the locked-drawer problem the cap exists to prevent. The
    // bounds are deliberately wider than the three the settings screen
    // offers, so they only catch a wrong value rather than a new choice.
    maxRingMs =
      intent
        .getLongExtra(EXTRA_MAX_RING_MS, AlarmStore.DEFAULT_MAX_RING_MS)
        .coerceIn(MIN_RING_MS, MAX_ALLOWED_RING_MS)

    // A second alarm arriving while one is ringing. The newer one wins and
    // the older is recorded as dismissed rather than silently dropped:
    // two reminders at the same minute is ordinary, and the person should
    // end up being told about the one that is on screen.
    if (ringingId != null && ringingId != id) {
      AlarmStore.pushAction(this, ringingId!!, Outcome.DISMISSED.wire)
      stopSound()
    }

    ringingId = id
    ringingTitle = title
    ringingBody = body
    AlarmStore.setRinging(this, id)

    // The type is passed explicitly from Q onwards rather than left to the
    // manifest. Both are legal, and being explicit is what makes a
    // `ForegroundServiceTypeException` on API 34 impossible: the system
    // compares what is started against what is declared, and a mismatch is a
    // crash at the moment an alarm fires — the worst possible moment to find
    // out.
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
      startForeground(
        NOTIFICATION_ID,
        notification(id, title, body),
        ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK,
      )
    } else {
      startForeground(NOTIFICATION_ID, notification(id, title, body))
    }
    hold()
    startSound()
    notifyListener(id, "ringing")

    giveUp?.let(handler::removeCallbacks)
    giveUp = Runnable { finish(Outcome.EXPIRED) }
    handler.postDelayed(giveUp!!, maxRingMs)
  }

  /**
   * Stop ringing, and say why.
   *
   * Every exit goes through here, which is what keeps the sound, the wake
   * lock, the notification and the recorded outcome from drifting apart —
   * four things that each have to happen exactly once.
   */
  private fun finish(outcome: Outcome) {
    val id = ringingId
    stopSound()

    giveUp?.let(handler::removeCallbacks)
    giveUp = null

    if (id != null) {
      // Written down before anything else, because the process is about to
      // end and whoever needs to know may not run for hours. Pressing Done
      // on a killed app has to survive until the app is next opened.
      AlarmStore.pushAction(this, id, outcome.wire)
      AlarmStore.setRinging(this, null)

      if (outcome == Outcome.SNOOZED) {
        // Re-armed here rather than left to JavaScript, so snooze works on
        // a phone that is offline with the app killed — which is the state
        // a phone is in at 3am, when snooze matters most.
        AlarmScheduler.schedule(
          this,
          Alarm(
            id = id,
            title = ringingTitle,
            body = ringingBody,
            atMs = System.currentTimeMillis() + snoozeMinutes * 60_000L,
            // The same cap the person chose, carried into the snoozed alarm.
            // Re-reading a default here would quietly reset a one-minute
            // ring to five the first time somebody pressed Snooze.
            maxRingMs = maxRingMs,
          ),
        )
      }
      notifyListener(id, outcome.wire)
    }

    ringingId = null

    // The notification goes when the alarm was dealt with and stays when it
    // was not. An expired alarm nobody reached is exactly the case where a
    // line in the shade afterwards is the only record that it happened.
    val keepNotification = outcome == Outcome.EXPIRED
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
      stopForeground(if (keepNotification) STOP_FOREGROUND_DETACH else STOP_FOREGROUND_REMOVE)
    } else {
      @Suppress("DEPRECATION")
      stopForeground(!keepNotification)
    }
    stopSelf()
  }

  override fun onDestroy() {
    stopSound()
    giveUp?.let(handler::removeCallbacks)
    runCatching { unregisterReceiver(screenOff) }
    super.onDestroy()
  }

  // --- the sound ------------------------------------------------------------

  private fun startSound() {
    val attributes =
      AudioAttributes.Builder()
        // The alarm stream, which is the one nobody mutes — because it is
        // the one that wakes them up. The notification stream is the one
        // people turn to zero in a meeting, and a reminder that rings
        // silently there is the bug this whole module descends from.
        .setUsage(AudioAttributes.USAGE_ALARM)
        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
        .build()

    player =
      runCatching {
          MediaPlayer().apply {
            setAudioAttributes(attributes)
            setDataSource(this@AlarmRingerService, soundUri())
            // The whole point. The file is sixty seconds and ends in
            // silence so it joins to itself without a click; looping is
            // what turns "rings for a minute" into "rings until somebody
            // deals with it", which is what `FLAG_INSISTENT` would have
            // given a notification and never could be reached from there.
            isLooping = true
            prepare()
            start()
          }
        }
        .getOrNull()

    vibrate()
  }

  /**
   * The bundled alarm, or the system's if it is somehow missing.
   *
   * The same `res/raw/reminder_alarm` the notification channel used to name,
   * so there is one recording in the build and not two. Falling back to the
   * default alarm ringtone rather than failing: a reminder that rings with
   * the wrong tone is a cosmetic problem, and one that does not ring is the
   * product not working.
   */
  private fun soundUri(): Uri {
    val id = resources.getIdentifier("reminder_alarm", "raw", packageName)
    if (id != 0) return Uri.parse("android.resource://$packageName/raw/reminder_alarm")
    return RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)
      ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION)
  }

  private fun vibrate() {
    vibrator =
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
        val manager =
          getSystemService(Context.VIBRATOR_MANAGER_SERVICE) as? VibratorManager
        manager?.defaultVibrator
      } else {
        @Suppress("DEPRECATION")
        getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator
      }

    // Repeating from index 0, so it runs as long as the sound does. The
    // channel used to carry a one-shot pattern that finished long before the
    // audio; against a looping alarm the two should end together.
    val timings = longArrayOf(0, 600, 400, 600, 400, 600, 400, 600)
    runCatching {
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
        vibrator?.vibrate(VibrationEffect.createWaveform(timings, 0))
      } else {
        @Suppress("DEPRECATION")
        vibrator?.vibrate(timings, 0)
      }
    }
  }

  private fun stopSound() {
    runCatching { player?.stop() }
    runCatching { player?.release() }
    player = null
    runCatching { vibrator?.cancel() }
    vibrator = null
    release()
  }

  // --- staying awake --------------------------------------------------------

  /**
   * Hold the CPU awake for as long as this rings.
   *
   * A device deep in Doze will start a service and then go straight back to
   * sleep, which stops playback part-way through a beep. The foreground
   * service alone does not prevent that; a wake lock does.
   *
   * Timed out at the ring cap plus a margin, so a bug in `finish` costs a
   * minute of battery rather than the whole of it.
   */
  private fun hold() {
    if (wakeLock?.isHeld == true) return
    val power = getSystemService(Context.POWER_SERVICE) as PowerManager
    wakeLock =
      power.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "toktok:alarm-ringer").apply {
        setReferenceCounted(false)
        runCatching { acquire(maxRingMs + 30_000L) }
      }
  }

  private fun release() {
    runCatching { if (wakeLock?.isHeld == true) wakeLock?.release() }
    wakeLock = null
  }

  // --- what it looks like ---------------------------------------------------

  private fun notification(id: String, title: String, body: String): Notification {
    channel()

    val builder =
      NotificationCompat.Builder(this, CHANNEL)
        .setContentTitle(title)
        .setContentText(body)
        .setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
        .setCategory(NotificationCompat.CATEGORY_ALARM)
        .setPriority(NotificationCompat.PRIORITY_MAX)
        .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
        // Not swipeable, and not dismissed by tapping. A swipe is easy half
        // asleep and afterwards indistinguishable from never having been
        // reminded, so the only ways out are the two buttons.
        .setOngoing(true)
        .setAutoCancel(false)
        // Silent, and this is the line that matters: the sound belongs to
        // the player in this service. A notification that also made a noise
        // would be two alarms slightly out of step.
        .setSilent(true)
        .addAction(0, "Done", action(ACTION_DONE, id))
        .addAction(0, "Snooze", action(ACTION_SNOOZE, id))
        .setContentIntent(openApp())

    // Over the lock screen rather than a line behind it. `true` is the
    // "this is urgent enough to interrupt" flag, which for an alarm it is.
    // Where the permission is not held the system downgrades this to a
    // heads-up banner by itself and the sound is unaffected.
    builder.setFullScreenIntent(openApp(), true)
    return builder.build()
  }

  /**
   * The channel this service posts on, created silent.
   *
   * Its id is versioned for the same reason every other channel in this app
   * is: Android freezes a channel's settings at creation and ignores every
   * later change, so the only way to ship a different setting is a different
   * id.
   */
  private fun channel() {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
    val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
    if (manager.getNotificationChannel(CHANNEL) != null) return
    manager.createNotificationChannel(
      NotificationChannel(CHANNEL, "Reminder alarms", NotificationManager.IMPORTANCE_HIGH).apply {
        description = "Rings when a reminder is due, until you deal with it."
        // Silent, deliberately. See `notification` above.
        setSound(null, null)
        enableVibration(false)
        setBypassDnd(false)
        lockscreenVisibility = Notification.VISIBILITY_PUBLIC
        setShowBadge(false)
      },
    )
  }

  private fun action(what: String, id: String): PendingIntent {
    val intent =
      Intent(this, AlarmRingerService::class.java).apply {
        action = what
        data = Uri.parse("toktok-alarm://$what/$id")
        putExtra(EXTRA_ID, id)
      }
    return PendingIntent.getService(
      this,
      0,
      intent,
      PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )
  }

  private fun openApp(): PendingIntent {
    val launch =
      packageManager.getLaunchIntentForPackage(packageName) ?: Intent(Intent.ACTION_MAIN)
    launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    return PendingIntent.getActivity(
      this,
      0,
      launch,
      PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )
  }

  private fun notifyListener(id: String, state: String) {
    runCatching { onStateChange?.invoke(id, state) }
  }

  /** Why an alarm stopped. The wire strings are what JavaScript reads. */
  internal enum class Outcome(val wire: String) {
    DONE("done"),
    SNOOZED("snooze"),
    /** Silenced without being dealt with — the power button, or a newer alarm. */
    DISMISSED("dismissed"),
    /** Asked to stop by the app. */
    STOPPED("stopped"),
    /** Rang the whole cap out with nobody there. */
    EXPIRED("expired"),
  }

  companion object {
    const val ACTION_RING = "com.toktok.alarmringer.service.RING"
    const val ACTION_DONE = "com.toktok.alarmringer.service.DONE"
    const val ACTION_SNOOZE = "com.toktok.alarmringer.service.SNOOZE"
    const val ACTION_STOP = "com.toktok.alarmringer.service.STOP"

    const val EXTRA_ID = "reminderId"
    const val EXTRA_TITLE = "title"
    const val EXTRA_BODY = "body"
    const val EXTRA_SNOOZE_MINUTES = "snoozeMinutes"
    const val EXTRA_MAX_RING_MS = "maxRingMs"

    private const val CHANNEL = "toktok.alarm-ringer-v1"
    private const val NOTIFICATION_ID = 8_401

    /** Matches `SNOOZE_MINUTES` in `lib/alarms.ts`; overridden per alarm. */
    private const val DEFAULT_SNOOZE_MINUTES = 10

    /**
     * The bounds a ring duration has to fall inside, whatever arrives.
     *
     * The duration itself is the person's — one, two or five minutes, from
     * `ringMinutes` in `lib/playback.ts`. These are not that choice; they are
     * the floor below which an alarm would stop mid-beep and read as broken,
     * and the ceiling above which a phone in a drawer becomes everybody
     * else's problem. Wider than the three options on purpose, so they only
     * ever catch a wrong value and never a new one.
     */
    const val MIN_RING_MS = 15 * 1_000L
    const val MAX_ALLOWED_RING_MS = 15 * 60 * 1_000L

    /**
     * Set by the module while JavaScript is alive, so a ring that happens
     * with the app open can be reflected on screen immediately rather than
     * on the next foreground. Null whenever it is not, which is most of the
     * time and is why [AlarmStore] is the real channel.
     */
    @Volatile
    @JvmStatic
    var onStateChange: ((String, String) -> Unit)? = null

    // `internal`, because `Alarm` is — a public function taking an internal
    // type will not compile, and widening `Alarm` to make it public would put
    // a data class on this module's surface that nothing outside it needs.
    internal fun ring(
      context: Context,
      alarm: Alarm,
      snoozeMinutes: Int = DEFAULT_SNOOZE_MINUTES,
    ) {
      val intent =
        Intent(context, AlarmRingerService::class.java).apply {
          action = ACTION_RING
          putExtra(EXTRA_ID, alarm.id)
          putExtra(EXTRA_TITLE, alarm.title)
          putExtra(EXTRA_BODY, alarm.body)
          putExtra(EXTRA_SNOOZE_MINUTES, snoozeMinutes)
          putExtra(EXTRA_MAX_RING_MS, alarm.maxRingMs)
        }
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
        context.startForegroundService(intent)
      } else {
        context.startService(intent)
      }
    }

    internal fun stop(context: Context) {
      val intent =
        Intent(context, AlarmRingerService::class.java).apply { action = ACTION_STOP }
      // A service that is not running refuses to be started from the
      // background on Android 8+, which is exactly the state "stop the alarm"
      // arrives in when there is no alarm. Nothing to stop is not an error.
      runCatching { context.startService(intent) }
    }
  }
}
