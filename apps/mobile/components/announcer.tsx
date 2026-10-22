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
 * While the app is in the foreground it can suppress the notification's own
 * sound, and that decision has to be made the instant the push arrives —
 * before anything has been spoken. So claiming it on a phone that then turns
 * out to have no voice would be trading the clip for nothing.
 *
 * This asks the engine, once, whether it has a voice for the language the
 * line will be in. With a voice, the clip stands down in the foreground and
 * the full line is read instead. Without one, the flag stays false and the
 * clip plays untouched. The failure direction is always the one that still
 * makes a sound.
 *
 * ## Why it no longer stands aside for the native speaker
 *
 * It used to, and the server backed that up by sending a *silent*
 * notification channel to any phone that claimed it could speak — so the
 * line would not be said twice over itself.
 *
 * A device settled it. The native service is woken by a data-only push, and
 * that push is dropped by Samsung's battery manager for an app it has put to
 * sleep, *and* demoted by Firebase's own rule about high-priority messages
 * that never produce a visible notification. Both happen to the same message
 * for the same reason — it is invisible by construction. Meanwhile the
 * silent channel did exactly what it was told. Silence on purpose plus a
 * service that never runs is silence, every time.
 *
 * So the arrangement is inverted. The notification is always audible,
 * carrying the clip on its own channel, because the system plays that whether
 * or not any of this app can run. On top of that:
 *
 * - **the app speaks the full line while it is open**, which is here, and is
 *   the one place that cannot be killed at the moment it is needed — if the
 *   app is open, it is running;
 * - **the native service speaks it when it does run**, which is a bonus for
 *   a closed phone rather than the carrier of the feature.
 *
 * Hearing the line twice is now possible. That is the intended failure: it is
 * strictly better than hearing nothing, which is what the clever version
 * delivered.
 */
import { useEffect } from 'react';
import { AppState } from 'react-native';
import * as Speech from 'expo-speech';

import { hush, pickVoice, setJsAnnouncerActive, speak } from '@/lib/announce';
import * as receipts from '@/lib/notification-receipts';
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

  // Whether to claim the foreground sound, decided once per language and
  // reported to the notification handler in `alarms.ts`.
  useEffect(() => {
    // It no longer stands aside for anything.
    //
    // Two versions of this deferred to the native speaker — first on the
    // capability alone, then on the capability and the switch — and both were
    // wrong in the same direction. The native service runs in a process woken
    // by a data-only push, and that push is dropped by Samsung's battery
    // manager and demoted by Firebase's own high-priority quota rules. So
    // "the native speaker has this" was a bet that lost, and losing it meant
    // nobody spoke at all.
    //
    // The app is the one place that cannot be killed at the moment it is
    // needed: if it is open, it is running. So it speaks whenever the person
    // asked for the name and the engine has a voice, and the native service
    // is an upgrade for when the app is closed rather than a replacement for
    // this. Hearing the line twice is possible and is the better failure.
    if (!playback().speakAloud) {
      // The recording only. The notification's own channel carries it and
      // the system plays it, which is the arrangement that cannot fail
      // quietly.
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
    // Only the person's own choice gates this now. If they asked for the
    // name and the app is open, the app says it.
    if (!playback().speakAloud) {
      // Noted, because "the switch is off" and "the engine refused" are the
      // two explanations for the same silence and they were indistinguishable
      // from outside the app. Three days went into the second one while the
      // first was also true.
      void receipts.spoke(payload.message_id ?? null, 'not attempted: the switch is off');
      return;
    }
    // eslint-disable-next-line no-console
    console.log(`[announce] speaking: ${payload.line}`);
    void receipts.spoke(payload.message_id ?? null, `attempted in ${payload.language ?? 'the default voice'}`);
    speak(payload.line, payload.language);
  });

  /**
   * A task or a reminder coming due, with the app open.
   *
   * The second caller of this component, and the reason speech stopped being
   * a property of chat. A place reminder that fires as somebody leaves the
   * house is the headline promise of the product — "you have a task: bring
   * groceries" — and it could not say a word, because every path that could
   * speak was reachable only by a message.
   *
   * The sentence is the server's, carried on the event: the wording and the
   * language have to be decided where the push is built, for a phone that
   * may be asleep, and a device that re-derived them would disagree with the
   * one that was asleep a moment ago.
   *
   * Empty means do not speak, and the server decides that — their switch, or
   * an insistent task that arrives as sixty seconds of alarm instead, where
   * a voice would be noise rather than information.
   */
  useSocketEvent('obligation:due', (payload) => {
    if (!playback().speakAloud) {
      void receipts.spoke(null, 'not attempted: the switch is off');
      return;
    }
    const line = payload.line?.trim();
    if (!line) return;
    // eslint-disable-next-line no-console
    console.log(`[announce] speaking a task: ${line}`);
    void receipts.spoke(null, `task attempted in ${payload.language ?? 'the default voice'}`);
    speak(line, payload.language ?? undefined);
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
