/**
 * Whether a message can be corrected or withdrawn, and whether an edit does
 * anything.
 *
 * Two predicates rather than two inline conditions in the bubble, because both
 * are easy to get subtly wrong and every way of getting them wrong is silent —
 * a PATCH for an id the server has never seen, a 403 after somebody already
 * chose "Edit", or an "edited" marker on a message nobody edited.
 *
 * Pure, so they can be tested without the Expo Router and Reanimated harness a
 * rendering test would need. `jest.config.js` explains why that harness is
 * deliberately absent.
 */

/** The parts of a message these decisions depend on. */
export interface Revisable {
  type: string;
  body: string | null;
  deleted_at: string | null;
  pending?: boolean;
  failed?: boolean;
}

/**
 * Whether to offer Edit and Delete at all.
 *
 * Yours, sent, still here, and a text message.
 *
 * The type check mirrors `MessageService.edit`, which refuses anything but text
 * outright — an image with a caption has a body and would otherwise pass this
 * check and then come back "Only text messages can be edited", after the person
 * had already chosen Edit. That is the exact failure this predicate exists to
 * prevent, so the rule is copied rather than approximated.
 *
 * The non-empty body is the server's rule too: an edit to nothing is a deletion
 * wearing the wrong hat, and deleting is its own confirmed action.
 */
export function canRevise(message: Revisable, mine: boolean): boolean {
  if (!mine) return false;
  if (message.type !== 'text') return false;
  if (message.deleted_at) return false;
  if (message.pending || message.failed) return false;
  return (message.body ?? '').trim().length > 0;
}

/**
 * Whether a saved edit would change anything.
 *
 * Trimmed on both sides, so adding and removing a trailing space is not an
 * edit. An emptied draft counts as a no-op rather than a deletion: deleting is
 * a separate, confirmed action, and an edit that silently became one would be
 * the most surprising thing in the feature.
 */
export function isNoOpEdit(draft: string, original: string): boolean {
  const next = draft.trim();
  if (!next) return true;
  return next === original.trim();
}
