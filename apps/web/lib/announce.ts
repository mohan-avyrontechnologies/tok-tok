/**
 * Saying an announcement out loud, in a browser.
 *
 * `speechSynthesis` rather than audio clips, and that is the whole
 * difference from the phone. The browser has a speech engine built in, so
 * the line can be spoken as written — with the person's actual name in it
 * — instead of being assembled from something recorded in advance. The
 * phone needs clips because a notification arriving while the app is
 * closed cannot run code; a tab that is open always can.
 *
 * ## Why this is quiet by default in practice
 *
 * Browsers refuse to speak until the page has been interacted with. That
 * is not a bug to work around: a tab that starts talking before anybody
 * has touched it is exactly the behaviour the rule exists to prevent. So
 * the first announcement after a cold page load is usually silent, and
 * every one after the first click is not. Nothing is shown about it,
 * because the notification itself is still there to be read.
 */

const SUPPORTED = ['en-IN', 'hi-IN', 'te-IN'] as const;

/** Whether this browser can speak at all. */
export function canSpeak(): boolean {
  return typeof window !== 'undefined' && 'speechSynthesis' in window;
}

/**
 * Pick a voice for this language, if one is installed.
 *
 * Exact tag first, then the base language — a machine with `hi-IN`
 * unavailable very often has `hi`, and Hindi in a slightly wrong accent is
 * enormously better than Hindi read by an English voice, which is
 * unintelligible rather than merely off.
 *
 * Returning null is fine and common: the engine then picks its default,
 * which is the right fallback for English and a poor one for the other
 * two. There is nothing better available, and refusing to speak would be
 * worse than speaking imperfectly.
 */
function voiceFor(language: string): SpeechSynthesisVoice | null {
  const voices = window.speechSynthesis.getVoices();
  if (voices.length === 0) return null;
  const exact = voices.find((voice) => voice.lang.replace('_', '-') === language);
  if (exact) return exact;
  const base = language.split('-')[0]!;
  return voices.find((voice) => voice.lang.toLowerCase().startsWith(base)) ?? null;
}

/**
 * Speak one announcement.
 *
 * Deliberately cancels anything already speaking. Five messages arriving
 * together should not produce five sentences queued back to back — by the
 * fourth, nobody is listening and the tab is just making noise. The latest
 * is the one worth hearing.
 *
 * Never throws. This is decoration on top of a notification that has
 * already been delivered and drawn; an engine that is missing, blocked or
 * out of voices should cost the sound and nothing else.
 */
export function speak(line: string, language: string | null | undefined): void {
  if (!canSpeak() || !line.trim()) return;

  const tag = (SUPPORTED as readonly string[]).includes(language ?? '')
    ? (language as string)
    : 'en-IN';

  try {
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(line);
    utterance.lang = tag;
    const voice = voiceFor(tag);
    if (voice) utterance.voice = voice;
    // Matches `apps/mobile/lib/announce.ts`, where the reasoning for 0.82
    // is written out: slow enough to catch the sender's name on a line
    // nobody is looking at, fast enough not to drag.
    utterance.rate = 0.82;
    window.speechSynthesis.speak(utterance);
  } catch {
    // An engine that refused. The notification is still on screen.
  }
}
