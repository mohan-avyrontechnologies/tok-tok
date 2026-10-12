/**
 * Taking notifications back out of the shade once they have been read.
 *
 * Nothing in this app ever did. Notifications arrived, and then stayed:
 * opening the chat, reading every message in it and closing the app left the
 * line sitting in the shade claiming there was something new. The only way to
 * clear it was to swipe it away by hand, so the shade slowly filled with
 * conversations that had already been read — at which point a notification
 * stops meaning anything, because the one that matters is indistinguishable
 * from the four above it that do not.
 *
 * A notification is a claim about the present, not a record of the past. The
 * moment the person is looking at the thing it was pointing them to, it is
 * false, and the app is the only thing that knows.
 *
 * ## Matching a notification to a conversation
 *
 * Every message push carries `conversation_id` in its data, and already has
 * to: the tap handler routes on it. So the match is on the payload rather
 * than on anything about the notification's presentation, which is also why
 * this works for notifications that arrived while the app was dead — the
 * payload comes back with them.
 *
 * `type` is checked too, narrowly. Reminders and obligation nudges live in
 * the same shade and are not about a conversation being unread: a reminder is
 * a moment somebody asked to be interrupted at, and it has not stopped being
 * that because they happened to open a chat.
 *
 * ## Why the decision is separated from the doing
 *
 * The filter below is the part that can be wrong in a way nobody sees. Too
 * narrow and the shade keeps filling, which is the bug this fixes; too wide
 * and it silently eats somebody's eleven o'clock reminder, which is worse
 * than the bug and would be blamed on anything but this file.
 */

import * as Notifications from 'expo-notifications';

/** As much of a delivered notification as the decision needs. */
export interface Presented {
  request: {
    identifier: string;
    content: { data?: Record<string, unknown> | null };
  };
}

/**
 * Which of these notifications are about a conversation now being read.
 *
 * Returns identifiers, because that is what dismissal takes.
 *
 * @param conversationId The thread that is on screen.
 */
export function readByOpening(conversationId: string, presented: Presented[]): string[] {
  if (!conversationId) return [];
  return presented
    .filter((item) => {
      const data = item.request.content.data;
      // Only message notifications. A reminder that happens to mention this
      // chat is still a reminder, and dismissing it would be the app
      // throwing away the alarm somebody set.
      if (!data || data.type !== 'message') return false;
      return data.conversation_id === conversationId;
    })
    .map((item) => item.request.identifier)
    // A notification with no identifier cannot be dismissed, and passing an
    // empty string to the native module is how you dismiss the wrong thing.
    .filter((identifier) => typeof identifier === 'string' && identifier.length > 0);
}

/**
 * Clear the notifications for a conversation somebody has just opened.
 *
 * Called when the thread comes into focus and again each time a message
 * arrives while it is on screen — the second one matters because a push for
 * the chat you are already reading is the most pointless notification the
 * app can produce, and the server has no way to know you are reading it.
 *
 * Every failure is swallowed, and deliberately. This is housekeeping behind a
 * screen somebody is using; a shade that failed to tidy itself is a
 * cosmetic complaint, and an error in front of somebody who opened a chat is
 * not.
 */
export async function clearConversation(conversationId: string): Promise<number> {
  try {
    const presented = await Notifications.getPresentedNotificationsAsync();
    const identifiers = readByOpening(conversationId, presented as Presented[]);
    await Promise.all(
      identifiers.map((identifier) =>
        Notifications.dismissNotificationAsync(identifier).catch(() => {}),
      ),
    );
    return identifiers.length;
  } catch {
    // No permission, no notification module, or a platform that does not
    // keep delivered notifications to begin with.
    return 0;
  }
}

/**
 * Clear everything, for sign-out.
 *
 * `alarms.clear` already cancels the departing person's *scheduled* alarms.
 * The ones that have already been delivered are the other half, and they are
 * the half with their messages in them: a notification left in the shade
 * naming a sender and quoting a line is readable by whoever signs in next,
 * on a phone the first person has already signed out of.
 */
export async function clearEverything(): Promise<void> {
  try {
    await Notifications.dismissAllNotificationsAsync();
  } catch {
    // Signing out is not allowed to fail on this.
  }
}
