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
 * Where "open" used to mean something much narrower than it sounds. The
 * listener for the spoken line was mounted inside the thread screen and
 * filtered on its own conversation id, so the line was read only if the
 * person already had that exact conversation on screen — which is the one
 * situation where an announcement has nothing to tell them. Everywhere else
 * in the app, the live path simply did not run, and what people heard was
 * the clip: fast, nameless, and indistinguishable from the feature being
 * broken.
 *
 * It is now mounted once for the whole signed-in app. See
 * `components/announcer.tsx`.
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

import { playback } from './playback-store';
import { speechRate } from './playback';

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

  // Resolved once so the error path can name it and fall back from it.
  const tag = VOICE_LANGUAGE[language ?? ''] ?? 'en-IN';
  const base = tag.split('-')[0] ?? tag;

  try {
    Speech.stop();
    Speech.speak(text, {
      language: tag,
      // Whatever this phone is set to, defaulting to `slow` — 0.7.
      //
      // A setting rather than a constant because the right answer is not the
      // same for everybody: 0.82 was chosen here as "a shade under default"
      // and was reported as still too fast to catch a name across a room,
      // while somebody holding the phone finds the slow reading laboured.
      // Both are right about their own situation.
      //
      // Read from the cache rather than from disk: this is called from a
      // socket handler that races five messages arriving together, and it has
      // to stay synchronous so the latest is the one that gets spoken. See
      // `playback-store.ts`.
      //
      // The bundled clips cannot follow this setting — they are recorded
      // once, at the slow default, and a notification played by the system
      // has no rate to set. So the app-closed path is always slow, which is
      // the right way round: that is the path where nobody is holding the
      // phone.
      rate: speechRate(playback().speechSpeed),
      onError: () => {
        // This used to be where a silent announcement ended, with nothing
        // written down. "The voice is silent" was then indistinguishable
        // from "the feature is off", "the volume is down" and "this phone
        // has no voice for en-IN" — four different problems with one
        // symptom and no way to tell them apart from outside.
        //
        // So it says so, and then tries once more with the bare language.
        // A phone with an English engine but no `en-IN` locale is the
        // common Indian device, and `en` reaches the same voice.
        // eslint-disable-next-line no-console
        console.warn(`[announce] no voice for ${tag}; retrying with ${base}`);
        if (base === tag) return;
        try {
          Speech.speak(text, {
            language: base,
            rate: speechRate(playback().speechSpeed),
            onError: () => {
              // eslint-disable-next-line no-console
              console.warn(`[announce] no voice for ${base} either; staying silent`);
            },
          });
        } catch {
          // The engine went away between the two calls.
        }
      },
    });
  } catch {
    // eslint-disable-next-line no-console
    console.warn('[announce] speech engine unavailable');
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

/**
 * Which language tag to speak a line in, given what this phone actually has.
 *
 * Separate and pure because the interesting cases are all failures, and a
 * failure in the announcement path is invisible by construction — it costs a
 * sound nobody was promised. Three answers:
 *
 * - the exact tag, when the engine has `te-IN`;
 * - the bare language, when it has `te` but not `te-IN` — a real and common
 *   case, and the reason the old code read Hindi and Telugu in an English
 *   voice or not at all;
 * - null, when there is no voice for this language at all, which is the
 *   answer that matters most: it means the clip must be left alone to play,
 *   because nothing here is going to say anything.
 */
export function pickVoice(
  available: readonly { language: string }[],
  wanted: string,
): string | null {
  const tag = wanted.toLowerCase();
  const base = tag.split('-')[0] ?? tag;
  const have = available.map((voice) => (voice.language || '').toLowerCase());

  if (have.includes(tag)) return wanted;
  // Any variant of the same language: `te-IN` wanted, `te` or `te-in` or
  // even `te_IN` present. The bare tag is what gets passed to the engine,
  // which resolves it to whichever variant it has.
  if (have.some((it) => it === base || it.replace('_', '-').split('-')[0] === base)) return base;
  return null;
}

/**
 * Whether the app is going to read announcements aloud itself.
 *
 * Set by the announcer once it has asked the engine what voices exist, and
 * read by the notification handler in `alarms.ts`, which has to decide
 * whether to let the clip play.
 *
 * It exists as a module flag rather than a prop because the two sides never
 * meet: one is a React component, the other is a handler the notifications
 * library calls from outside React with no context available. A wrong answer
 * is a doubled announcement or a silent one, so the default is `false` —
 * which is the clip, which is what shipped for months.
 */
let speaking = false;

export function setJsAnnouncerActive(active: boolean): void {
  speaking = active;
}

export function jsAnnouncerActive(): boolean {
  return speaking;
}
