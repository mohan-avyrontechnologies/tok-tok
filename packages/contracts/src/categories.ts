/**
 * What a message was classified as, for the label in the thread.
 *
 * Mirrors `CATEGORIES` and `ANNOUNCING` in
 * `services/api/toktok/core/announcements.py`. The server decides — it does
 * the classifying and it decides who gets interrupted — and this exists so
 * both clients draw the same word in the same colour for the same answer.
 *
 * ## Why the spoken line is not here
 *
 * The announcement ("Hey Uday, you got a meeting message") is built on the
 * server, in the recipient's language, and arrives in the push payload. It
 * has to: it is the *title* of a notification for a phone that may have
 * been asleep for hours, so it exists long before any client is involved.
 * What is here is only the label, which is drawn fresh each time the thread
 * is rendered and so can be translated by whoever is reading.
 */

/** Every category the classifier may return, in the server's order. */
export const CATEGORIES = [
  'urgent',
  'meeting',
  'deadline',
  'approval',
  'payment',
  'task',
  'personal',
  'other',
] as const;

export type Category = (typeof CATEGORIES)[number];

/**
 * The categories that may be announced.
 *
 * `personal` and `other` are absent and the server will refuse them too.
 * Kept here so a settings screen offers only what can actually be turned
 * on — a toggle that does nothing is worse than a missing toggle.
 */
export const ANNOUNCING: readonly Category[] = [
  'urgent',
  'meeting',
  'deadline',
  'approval',
  'payment',
  'task',
];

/** Whether a value off the wire is a category we know how to draw. */
export function isCategory(value: unknown): value is Category {
  return typeof value === 'string' && (CATEGORIES as readonly string[]).includes(value);
}

/**
 * Whether a category is worth showing as a label at all.
 *
 * `personal` and `other` are not. Between them they are most chat, and a
 * label on every message is not a label — it is a column of noise that
 * teaches people to stop seeing it. The point of the label is that the few
 * messages carrying one stand out.
 */
export function worthLabelling(category: unknown): category is Category {
  return isCategory(category) && category !== 'personal' && category !== 'other';
}

/**
 * What the label says, per language.
 *
 * The three the product supports. A tag that is not one of them falls back
 * to English rather than showing a raw enum, which is what a missing key
 * would put on screen.
 */
const WORDS: Record<string, Record<Category, string>> = {
  'en-IN': {
    urgent: 'Urgent',
    meeting: 'Meeting',
    deadline: 'Deadline',
    approval: 'Approval',
    payment: 'Payment',
    task: 'Task',
    personal: 'Personal',
    other: 'Other',
  },
  'hi-IN': {
    urgent: 'ज़रूरी',
    meeting: 'मीटिंग',
    deadline: 'डेडलाइन',
    approval: 'अनुमोदन',
    payment: 'पेमेंट',
    task: 'काम',
    personal: 'निजी',
    other: 'अन्य',
  },
  'te-IN': {
    urgent: 'అత్యవసరం',
    meeting: 'మీటింగ్',
    deadline: 'గడువు',
    approval: 'ఆమోదం',
    payment: 'చెల్లింపు',
    task: 'పని',
    personal: 'వ్యక్తిగతం',
    other: 'ఇతర',
  },
};

/** The label for this category, in this language. */
export function categoryLabel(category: Category, language: string | null | undefined): string {
  const words = WORDS[language ?? ''] ?? WORDS['en-IN']!;
  return words[category];
}

/**
 * How the label should read at a glance.
 *
 * Three tiers rather than eight colours. `urgent` is the only one that
 * should pull the eye across a screen; the rest are information, not
 * alarm. Returning a tier instead of a colour keeps the palette on each
 * platform where it belongs — web has CSS tokens, mobile has a theme
 * object, and neither can use the other's spelling.
 */
export type CategoryTone = 'alarm' | 'notable' | 'quiet';

export function categoryTone(category: Category): CategoryTone {
  if (category === 'urgent') return 'alarm';
  if (category === 'personal' || category === 'other') return 'quiet';
  return 'notable';
}

/**
 * The spoken announcement, built on the client.
 *
 * A second copy of `announcement_line` in `core/announcements.py`, and the
 * duplication is forced rather than careless. The server builds the line
 * for a *push notification*, and a push is only ever sent to somebody who
 * is offline — so a tab that is open never receives one and has nothing to
 * read out. It has what it needs to build the line itself: the category is
 * on the message, and the name and language belong to whoever is logged in.
 *
 * `test_client_categories.py` compares the words and the templates against
 * the Python, so the two cannot drift into saying different things.
 */
const LINES: Record<string, { template: string; words: Record<string, string> }> = {
  'en-IN': {
    // The article lives in the word, not the slot. "you got a approval
    // message" is what a bare noun produces for two of the six.
    template: 'Hey {name}, you got {what} message',
    words: {
      urgent: 'an urgent',
      meeting: 'a meeting',
      deadline: 'a deadline',
      approval: 'an approval',
      payment: 'a payment',
      task: 'a task',
    },
  },
  'hi-IN': {
    template: '{name}, आपको एक {what} मैसेज आया है',
    words: {
      urgent: 'ज़रूरी',
      meeting: 'मीटिंग',
      deadline: 'डेडलाइन',
      approval: 'अनुमोदन',
      payment: 'पेमेंट',
      task: 'काम',
    },
  },
  'te-IN': {
    template: '{name} గారు, మీకు ఒక {what} సందేశం వచ్చింది',
    words: {
      urgent: 'అత్యవసర',
      meeting: 'మీటింగ్',
      deadline: 'గడువు',
      approval: 'ఆమోదం',
      payment: 'చెల్లింపు',
      task: 'పని',
    },
  },
};

/** What to call somebody whose display name we do not have. */
const SOMEBODY: Record<string, string> = {
  'en-IN': 'there',
  'hi-IN': 'नमस्ते',
  'te-IN': 'హలో',
};

/**
 * The sentence to speak for a message of this category.
 *
 * Returns null when there is nothing to say — a category that is not
 * announced, or one with no wording. Null rather than a fallback sentence,
 * because the caller's next step is to make a noise and "" would make it
 * make one about nothing.
 */
export function announcementLine(
  category: Category,
  name: string | null | undefined,
  language: string | null | undefined,
): string | null {
  if (!(ANNOUNCING as readonly string[]).includes(category)) return null;
  const entry = LINES[language ?? ''] ?? LINES['en-IN']!;
  const what = entry.words[category] ?? LINES['en-IN']!.words[category];
  if (!what) return null;
  const who = (name ?? '').trim() || SOMEBODY[language ?? ''] || SOMEBODY['en-IN']!;
  return entry.template.replace('{name}', who).replace('{what}', what);
}
