'use client';

/**
 * The one place the web app reads an announcement aloud.
 *
 * ## Why this is not in the thread
 *
 * It was, filtered on that thread's conversation id — so the line was
 * spoken only to somebody already looking at the conversation the message
 * arrived in, which is the one case where an announcement tells them
 * nothing they cannot see. On the chat list, in another thread, in notes or
 * settings, no listener existed and nothing was said.
 *
 * `message:announced` is a user-room event: the server sends it to the
 * person, not to a conversation, precisely because the line carries their
 * name and is in their language. Scoping it to a screen threw that away.
 *
 * Renders nothing. Mounted once in the signed-in layout, which is the
 * smallest scope that matches what the event actually addresses.
 */

import { speak } from '@/lib/announce';
import { useSocketEvent } from '@/lib/socket';

export function Announcer() {
  useSocketEvent('message:announced', (payload) => {
    // No conversation filter, deliberately. See above.
    speak(payload.line, payload.language);
  });

  return null;
}
