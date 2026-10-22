/**
 * Which voice is which person, on the client.
 *
 * Mirrors `services/api/toktok/core/speakers.py`. The duplication is
 * deliberate and the agreement between the two is load-bearing: the server
 * decides who a task belongs to, the client decides what the transcript
 * reads, and if they disagree about what `Speaker 2` means then the page
 * credits one person while the task goes to another.
 *
 * Its own module rather than part of `recordings.ts` because that file pulls
 * in `expo-audio` — these are three pure functions, and they should be
 * testable without a recorder.
 */

/**
 * Who one of the transcript's voices belongs to.
 *
 * Diarisation can say that two voices differ and cannot say whose they are,
 * so this is the person's own answer. `user_id` is what the server attributes
 * tasks with; `name` is what goes above the words, and stands alone for
 * somebody who is not in the app at all.
 */
export interface Speaker {
  user_id?: string | null;
  name?: string | null;
  /**
   * Whether this voice is the person reading. Decided by the server so that
   * two clients cannot answer the question this feature is named after in
   * two different ways.
   */
  is_me: boolean;
}

/** A task that changed hands when the voices were identified. */
export interface MovedTask {
  obligation_id: string;
  task: string;
  owner_id: string;
  previous_owner_id: string;
}

/** `speaker  2` → `Speaker 2`, anything else → null. One spelling per voice. */
export function canonicalLabel(label: string | null | undefined): string | null {
  const found = /^\s*speaker\s*(\d{1,3})\s*$/i.exec(label ?? '');
  return found ? `Speaker ${Number(found[1])}` : null;
}

/**
 * What to print above a turn.
 *
 * Falls back to the label, which is the truth when nobody has said who was
 * speaking — never to nothing, because an unlabelled turn is unreadable in a
 * different way. A label is looked up canonically, since the segment carries
 * whatever spelling the model wrote and the map holds one.
 */
export function speakerName(label: string, speakers?: Record<string, Speaker>): string {
  const voice = speakers?.[canonicalLabel(label) ?? label];
  return voice?.name || label;
}

/** The distinct voices in a transcript, in the order they first speak. */
export function speakersIn(segments?: { speaker: string }[]): string[] {
  const seen: string[] = [];
  for (const segment of segments ?? []) {
    const label = canonicalLabel(segment.speaker);
    if (label && !seen.includes(label)) seen.push(label);
  }
  return seen;
}
