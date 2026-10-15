/**
 * The one place the app reads an announcement aloud.
 *
 * ## Why this is not in the thread screen
 *
 * It was, and that was the bug. `message:announced` is a user-room event —
 * the line has the recipient's own name in it — and the listener sat inside
 * the thread screen, filtered on that screen's conversation id. So the live
 * line was spoken only when the person was already looking at the
 * conversation the message arrived in: the single case where an announcement
 * has nothing to say that the screen is not already showing.
 *
 * Everywhere else — the chat list, a different thread, the notes tab — no
 * listener existed, so nothing was spoken and what people actually heard was
 * the bundled clip the notification carries. Which is nameless and fast, and
 * is exactly what was reported: "a fast 'you got a meeting message' with no
 * name".
 *
 * Mounted once, under the lock, for the whole signed-in app.
 *
 * ## Why it checks for a voice before claiming the sound
 *
 * The clip and the spoken line are two sounds for one event, and whichever
 * is going to happen has to be decided *before* the notification is
 * presented — the clip is the notification's own sound, and muting it is a
 * yes/no answered the instant the push arrives.
 *
 * So this asks the engine, once, whether it has a voice for the language the
 * line will be in. With a voice: the clip is muted while the app is in the
 * foreground and this speaks instead, with the name. Without one: the flag
 * stays false, nothing is muted, and the clip plays exactly as it did
 * before. The failure direction is the one that still makes a sound.
 *
 * ## And why it stands aside for the native speaker
 *
 * A build carrying the native announce-speaker module reads the line itself,
 * in every app state, from a service woken by its own push — and the server
 * sends those builds a *silent* notification channel precisely because the
 * sound is no longer the system's job. Speaking here as well would be the
 * same sentence twice, a word apart, over itself.
 */
import { useEffect } from 'react';
import { AppState } from 'react-native';
import * as Speech from 'expo-speech';

import * as speaker from '@/modules/announce-speaker';
import { hush, pickVoice, setJsAnnouncerActive, speak } from '@/lib/announce';
import { useAuth } from '@/lib/auth';
import { playback } from '@/lib/playback-store';
import { useSocketEvent } from '@/lib/socket';

/** What `expo-speech` is asked for, per app language. */
const VOICE_LANGUAGE: Record<string, string> = {
  'en-IN': 'en-IN',
  'hi-IN': 'hi-IN',
  'te-IN': 'te-IN',
};

export function Announcer() {
  const { user } = useAuth();
  const language = user?.preferred_language ?? null;

  // Whether to claim the sound, decided once per language and reported to
  // the notification handler. Native speech wins outright; otherwise it
  // depends on this phone having a voice.
  useEffect(() => {
    // Stand aside only when the native speaker is *actually the one being
    // used*, which is both conditions and not just the capability.
    //
    // This read `speaker.isAvailable()` alone, and that left a hole with no
    // sound in it. `push.register` reports `speakAloud && isAvailable()`, so
    // with the switch off the server sends the clip channel and expects the
    // system to make the sound — while this stood aside anyway, waiting for
    // a service nobody had asked to speak. A capable phone with the switch
    // off therefore had no live line at all.
    const nativeOwnsIt = playback().speakAloud && speaker.isAvailable();
    if (nativeOwnsIt) {
      // eslint-disable-next-line no-console
      console.log('[announce] the native speaker owns this; staying quiet here');
      setJsAnnouncerActive(false);
      return;
    }

    let cancelled = false;
    void (async () => {
      const wanted = VOICE_LANGUAGE[language ?? ''] ?? 'en-IN';
      try {
        const voices = await Speech.getAvailableVoicesAsync();
        if (cancelled) return;
        const picked = pickVoice(voices, wanted);
        setJsAnnouncerActive(picked !== null);
        // eslint-disable-next-line no-console
        console.log(
          `[announce] ${voices.length} voice(s); ${wanted} → ${picked ?? 'none, leaving the clip'}`,
        );
      } catch {
        // No engine at all, or a device that refuses to enumerate. The clip
        // keeps the sound, which is the whole point of defaulting to false.
        if (!cancelled) setJsAnnouncerActive(false);
      }
    })();

    return () => {
      cancelled = true;
      setJsAnnouncerActive(false);
    };
  }, [language]);

  useSocketEvent('message:announced', (payload) => {
    // No conversation filter. The event is addressed to this user, not to a
    // screen, and the whole reason it exists is to be heard when they are
    // not looking at the thread.
    //
    // The same both-conditions test as above, for the same reason: a phone
    // that merely *could* speak natively is not a phone the server is
    // sending silent channels to.
    if (playback().speakAloud && speaker.isAvailable()) return;
    // eslint-disable-next-line no-console
    console.log(`[announce] speaking: ${payload.line}`);
    speak(payload.line, payload.language);
  });

  // Stop mid-sentence when the app goes away. Android tears the process down
  // around `expo-speech` rather than stopping it, which leaves a phone
  // finishing a sentence about a message the person has already stopped
  // reading.
  useEffect(() => {
    const subscription = AppState.addEventListener('change', (next) => {
      if (next !== 'active') hush();
    });
    return () => subscription.remove();
  }, []);

  return null;
}
