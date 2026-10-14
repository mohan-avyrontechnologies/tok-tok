/**
 * Saying an announcement out loud, on a phone.
 *
 * Two mechanisms, and which one runs is decided by something outside this
 * file: whether the app is open.
 *
 * ## App open: live speech
 *
 * `expo-speech` reads the line as written, with the person's actual name in
 * it, in their language. This is what runs here.
 *
 * ## App closed: a bundled clip, played by the notification
 *
 * Nothing here runs. A data push to a killed Android app cannot reliably
 * start a process, play audio and finish before the system stops it — and
 * the approaches that try (foreground services, high-priority wake-ups) are
 * exactly what Doze, battery optimisation and OEM task-killers exist to
 * prevent. Anything built on them works on a developer's phone and fails on
 * a user's.
 *
 * So the sound is the notification's own sound: a clip bundled in the app,
 * one per category per language, chosen by which *channel* the server sends
 * on. The system plays it, which means it plays whether or not the app can
 * run, and it respects Do Not Disturb, the notification volume and any
 * per-channel choice the person has made — none of which a custom player
 * would.
 *
 * What that costs: the clip cannot contain either name, because it was
 * recorded before the message existed. A closed phone says "you got a
 * meeting message"; an open one says "Hey Uday, you got a meeting message
 * from Akshay". The sender is the half people care about most, and it is the
 * half only the live path can say. The alternative — names in the clip —
 * would mean synthesising and downloading audio per message per recipient,
 * for a notification that usually goes unheard.
 */
import * as Speech from 'expo-speech';

/** What `expo-speech` wants, which is not quite a BCP-47 tag. */
const VOICE_LANGUAGE: Record<string, string> = {
  'en-IN': 'en-IN',
  'hi-IN': 'hi-IN',
  'te-IN': 'te-IN',
};

/**
 * Speak one announcement.
 *
 * Stops anything already speaking. Five messages arriving together should
 * not queue five sentences — by the fourth nobody is listening and the
 * phone is just making noise. The latest is the one worth hearing.
 *
 * Never throws. This is a sound on top of a notification that has already
 * been delivered and drawn; a missing voice should cost the sound and
 * nothing else.
 */
export function speak(line: string, language: string | null | undefined): void {
  const text = (line ?? '').trim();
  if (!text) return;

  try {
    Speech.stop();
    Speech.speak(text, {
      language: VOICE_LANGUAGE[language ?? ''] ?? 'en-IN',
      // Slower than conversational, and further under than it first looks
      // worth going. 0.95 was "a shade under default" and still read as
      // hurried: this line is the whole notification for somebody who is not
      // looking at the phone, often across a room, and it now carries a
      // second proper noun — the sender's name — which is the part a listener
      // most needs time to catch. Names are also what a TTS engine renders
      // least predictably.
      //
      // 0.8 is the floor before it starts to drag; 0.85 is close enough to
      // the old value to not be worth the change. 0.82 is deliberate rather
      // than a midpoint — it is the slowest setting that still sounds like a
      // person telling you something rather than a machine reading to you.
      //
      // `apps/web/lib/announce.ts` carries the same number for the same
      // reason: the same sentence read at two speeds on two devices sounds
      // like a bug in whichever one you hear second.
      rate: 0.82,
      onError: () => {
        // A language with no installed voice. Android falls back to its
        // default engine, which is wrong for Hindi and Telugu and still
        // better than silence — and when it cannot, this is where it ends.
      },
    });
  } catch {
    // The engine was unavailable. The notification is still there.
  }
}

/** Stop talking — leaving a thread, or backgrounding the app. */
export function hush(): void {
  try {
    Speech.stop();
  } catch {
    // Nothing was speaking.
  }
}
