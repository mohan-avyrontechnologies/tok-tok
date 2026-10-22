package com.toktok.announcespeaker

import android.util.Log
import com.google.firebase.messaging.RemoteMessage
import expo.modules.notifications.service.ExpoFirebaseMessagingService

/**
 * The only place in this app where a push reaches native code.
 *
 * ## Why it had to be a subclass
 *
 * `expo-notifications` owns the Firebase messaging service. It is what draws
 * every notification, registers every token and feeds the JavaScript
 * listeners, and Firebase resolves `MESSAGING_EVENT` to exactly one service —
 * the highest-priority match. Declaring a second one at the default priority
 * takes over, and taking over without delegating would silently break all
 * push in the app.
 *
 * So this extends expo's service and hands it everything that is not ours.
 * The class is `open` and `onMessageReceived` is overridable, which is what
 * makes this a supported seam rather than a fork.
 *
 * ## Why there are two messages per announcement
 *
 * This is the part worth reading before changing anything here.
 *
 * Firebase only calls `onMessageReceived` for a message carrying a
 * `notification` payload when the app is in the **foreground**. Backgrounded
 * or killed, the system tray draws it and no app code runs at all — which is
 * precisely the case this module exists for. A data-only message is the
 * reverse: it always reaches here, at any app state, and draws nothing by
 * itself.
 *
 * The server therefore sends two things for an announced message. The
 * ordinary `notification` push, unchanged, which draws the banner the way it
 * always has; and a small data-only push marked `speak`, which exists only to
 * wake this service up. The first is left alone deliberately — it is the path
 * that is known to work, and putting speech in front of it would have meant
 * rewriting how every notification in the app gets drawn.
 *
 * The marked message is *not* passed to `super`. Expo's delegate would try to
 * build a notification out of it and post an empty one beside the real
 * banner.
 */
class ToktokMessagingService : ExpoFirebaseMessagingService() {
  override fun onMessageReceived(remoteMessage: RemoteMessage) {
    val data = remoteMessage.data

    // Logged before the branch, so a capture shows the push arriving even
    // when it turns out not to be ours. "Did the data-only push arrive" was
    // a question nothing on the phone could answer.
    Log.i("AnnounceSpeaker", "push received: speak=${data[KEY_SPEAK] ?: "0"} keys=${data.keys}")

    if (data[KEY_SPEAK] == "1") {
      // Ours alone, and it draws nothing. Deliberately not delegated: this
      // message has no title and no body, and expo's delegate would post a
      // blank notification next to the real one.
      speak(data)
      return
    }

    super.onMessageReceived(remoteMessage)
  }

  private fun speak(data: Map<String, String>) {
    val line = data[KEY_LINE]?.trim().orEmpty()
    if (line.isEmpty()) return

    AnnounceSpeakerService.speak(
      context = this,
      line = line,
      language = data[KEY_LANGUAGE]?.trim().orEmpty(),
      // The bundled recording, for when the engine cannot read the line.
      // Carried in the push rather than derived here, because which clip
      // matches a category and a language is the server's decision and is
      // already in `clip_name`.
      clip = data[KEY_CLIP]?.trim().orEmpty(),
      // Whether the notification that arrived with this made a *chime*
      // rather than speaking the clip.
      //
      // It changes two things, and getting either wrong is audible. The
      // chime must not be ducked — it is the half-second that guarantees
      // somebody heard anything at all — and the line must start after it
      // rather than over it, or the tone and the voice overlap and sound
      // like two notifications.
      //
      // Sent by the server, not inferred here: the server is what chose the
      // channel, from what this phone reported it could do, and a second
      // guess at the same question is a second thing that can be wrong.
      chimed = data[KEY_CHIME] == "1",
    )
  }

  companion object {
    /** Marks the data-only message that exists only to be spoken. */
    const val KEY_SPEAK = "speak"
    const val KEY_LINE = "announce_line"
    const val KEY_LANGUAGE = "announce_language"
    const val KEY_CLIP = "announce_clip"

    /** "1" when the notification's own sound was the chime. */
    const val KEY_CHIME = "announce_chime"
  }
}
