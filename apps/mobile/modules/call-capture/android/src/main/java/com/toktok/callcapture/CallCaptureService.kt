package com.toktok.callcapture

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat

/**
 * Keeps the capture alive once the app is no longer on screen.
 *
 * Which is immediately. The whole journey is: be on a call, open Tok-Tok,
 * press record, go back to the call. The app is backgrounded within a second
 * of recording starting, and Android hands audio to a backgrounded app only
 * while it runs a foreground service — so without this the feature would
 * record the one second somebody spent looking at it.
 *
 * The notification is not decoration either. A recording that keeps running
 * with nothing on screen to say so is a recording somebody forgets about, and
 * on a call there is a second person who has a stake in knowing.
 */
class CallCaptureService : Service() {
  override fun onBind(intent: Intent?): IBinder? = null

  override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
    createChannel()
    val notification = NotificationCompat.Builder(this, CHANNEL)
      .setContentTitle("Recording this call")
      .setContentText("Tok-Tok is recording the call you are on.")
      .setSmallIcon(android.R.drawable.ic_btn_speak_now)
      .setOngoing(true)
      .setCategory(NotificationCompat.CATEGORY_SERVICE)
      .setSilent(true)
      .setShowWhen(false)
      .build()

    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
      startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
    } else {
      startForeground(NOTIFICATION_ID, notification)
    }

    // Not sticky. If the process dies the recorder died with it, and a
    // service restarted without one would hold a notification about a
    // recording that is not happening.
    return START_NOT_STICKY
  }

  private fun createChannel() {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
    val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
    if (manager.getNotificationChannel(CHANNEL) != null) return
    manager.createNotificationChannel(
      NotificationChannel(CHANNEL, "Call recording", NotificationManager.IMPORTANCE_LOW).apply {
        description = "Shown while Tok-Tok is recording a call."
        setShowBadge(false)
      },
    )
  }

  companion object {
    private const val CHANNEL = "toktok.call-capture"
    private const val NOTIFICATION_ID = 8_312

    fun start(context: Context) {
      val intent = Intent(context, CallCaptureService::class.java)
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
        context.startForegroundService(intent)
      } else {
        context.startService(intent)
      }
    }

    fun stop(context: Context) {
      context.stopService(Intent(context, CallCaptureService::class.java))
    }
  }
}
