/**
 * Telling the server a notification arrived, and noting it down here.
 *
 * ## The gap this closes
 *
 * Everything in the delivery log up to this point is what the *server* did:
 * what it classified, which channel it named, what Firebase answered.
 * Whether a sound came out of a phone is a fact only the phone has, and the
 * space between those two is where this feature spent its worst days — a
 * push the provider accepted, on a channel that existed, and silence in the
 * room.
 *
 * ## Two records, on purpose
 *
 * The server gets a receipt, which is what makes latency measurable and what
 * completes the delivery log. The phone keeps its own short list, which is
 * what survives having no network and what can be screenshotted instead of
 * plugging the phone into a laptop.
 *
 * ## What cannot be covered, and why that is not a bug
 *
 * A notification that arrives while the app is not running executes no
 * JavaScript. Nothing reports it, nothing notes it, and the row keeps a null
 * receipt for ever. That is honest: reading it as "lost" would mark every
 * closed-app delivery as a failure, and those are both the majority and the
 * ones that work best.
 */
import { api } from './api';
import { note } from './notification-events';

/**
 * Report an arrival, and note it.
 *
 * `age_ms` rather than an instant, deliberately: a phone's absolute clock
 * can be minutes out, and a skewed clock would produce a latency reading
 * that is wrong in a way nobody could spot. The gap between two readings of
 * the same clock is sound whatever that clock is set to.
 *
 * Never throws. This runs beside something time-sensitive — drawing a
 * notification, speaking a line — and a diagnostic that can break the thing
 * it observes is worse than no diagnostic.
 */
export async function arrived(
  messageId: string | null,
  what: string,
  receivedAtMs = Date.now(),
): Promise<void> {
  void note(`push arrived: ${what}`, messageId ?? undefined);
  if (!messageId) return;
  try {
    await api.POST('/v1/notifications/receipts', {
      body: {
        message_id: messageId,
        age_ms: Math.max(0, Date.now() - receivedAtMs),
        detail: what,
      },
    });
  } catch {
    // Offline, or the message has no row yet. The phone's own note stands.
  }
}

/** Note what the speech engine did. Local only: the server cannot know. */
export async function spoke(messageId: string | null, outcome: string): Promise<void> {
  void note(`speech ${outcome}`, messageId ?? undefined);
}
