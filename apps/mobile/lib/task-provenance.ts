/**
 * Where a task came from, when that is what somebody needs in order to answer.
 *
 * A task about *you* is created live and says "Added: …". A task about
 * somebody else waits for their Accept, and what it has to say is different:
 * not what the product did, but who said it and where. "Send the deck" on its
 * own reads as something you agreed to. "From Sharath's recording / Send the
 * deck" reads as a question, which is what it is.
 *
 * Its own module for the same reason `task-importance.ts` is: the words are
 * load-bearing. Accept and "Not mine" are a consent decision, and a person
 * cannot make it from a sentence with no origin on it — "is this mine?"
 * cannot be answered without "who said so?". Kept as a function over the row
 * rather than built inline on the screen so the wording can be tested, and so
 * the web client says the same thing when its turn comes.
 */
import type { ViewItem } from './obligations';

/** What a source is called in a sentence a person reads. */
const SOURCES: Record<string, string> = {
  recording: 'recording',
  message: 'message',
};

/**
 * "From Sharath's recording", or the nearest true thing.
 *
 * Falls back through what the row actually knows rather than inventing a
 * name: the other party's name when there is an account, and otherwise the
 * one thing that always holds — that nobody has agreed to this and it is
 * chasing no one.
 *
 * There was an `asked_by_text` in this chain, for "asked by Amma" when the
 * transcript named somebody with no account. It was a field with no column
 * behind it that nothing ever set, so the branch reading it could never be
 * taken; it has been removed from the API and from here.
 *
 * Never returns an empty string. A blank line where the provenance should be
 * is worse than a vague one: it reads as a rendering bug and tells somebody
 * nothing about the decision in front of them.
 */
export function cameFrom(
  item: Pick<ViewItem, 'other_party_name' | 'source_kind'>,
): string {
  const who = item.other_party_name?.trim() || null;
  const where = item.source_kind ? SOURCES[item.source_kind] : undefined;
  if (who && where) return `From ${who}'s ${where}`;
  if (who) return `From ${who}`;
  return 'Waiting for you to accept';
}

/**
 * "Waiting for Rahul to accept", from the other side of the same row.
 *
 * The person whose recording created it needs this one, and needs it to be
 * distinguishable from agreement: "I told Rahul" and "Rahul agreed" are
 * different facts, and only one of them means the work is going to happen.
 * They are also the only person who can take it back, which is the other
 * reason the row has to appear on their list at all.
 */
export function waitingOn(item: Pick<ViewItem, 'other_party_name'>): string {
  const who = item.other_party_name?.trim();
  return who ? `Waiting for ${who} to accept` : 'Waiting to be accepted';
}
