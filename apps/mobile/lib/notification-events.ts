/**
 * The last twenty things that happened to a notification on this phone.
 *
 * ## Why on the phone and not only on the server
 *
 * The server's delivery log knows what it sent and what the provider
 * answered. It cannot know what the phone did next, and that gap is where
 * this feature spent its worst days: a push the provider accepted, on a
 * channel that existed, and silence in the room.
 *
 * So the phone keeps its own short record — a push arrived, speech was
 * attempted, the engine refused — and reports the same facts to the server
 * where it can. The screen shows this list because it is the one that
 * survives having no network, and because it can be screenshotted instead of
 * plugging the phone into a laptop. That is the whole point: five
 * investigations began with a USB cable, and none of them needed to.
 *
 * ## Twenty, and a ring
 *
 * Long enough to cover a test matrix in one sitting, short enough to write
 * synchronously on a path that is already doing something time-sensitive.
 * A log that grows is a log that eventually costs something, and nothing
 * here is worth that.
 */
import * as SecureStore from 'expo-secure-store';

/**
 * Stored where the rest of this app's small state lives.
 *
 * `expo-secure-store` is heavier than this needs — it is backed by Keystore
 * and meant for secrets — and it is what this build has. `AsyncStorage` is
 * the obvious choice and is a native dependency, so adding it would mean a
 * new APK for a diagnostic; `expo-file-system`'s current API is a
 * synchronous `File` class whose typings this build does not expose
 * cleanly. Using the proven one is worth more than using the tidy one:
 * `share-service.ts` already keeps its stored share here.
 *
 * Nothing in the log is sensitive, which is the one thing that makes the
 * trade safe rather than merely convenient: it holds "push arrived" and
 * "speech refused", never a message.
 */
const KEY = 'toktok.notification-events';

/** How many are kept. The oldest goes when a twenty-first arrives. */
export const KEEP = 20;

export interface NotificationEvent {
  /** When, by this phone's clock. Shown as a time, never used for latency. */
  at: number;
  /**
   * What happened, in the app's own words: "push arrived", "spoke",
   * "speech refused: no Telugu voice", "announcement over socket".
   */
  what: string;
  /** The message it was about, when there is one, for joining to the server. */
  messageId?: string;
}

let cache: NotificationEvent[] | null = null;

/**
 * Note something down.
 *
 * Never throws and never awaited by its callers: this runs on the path that
 * is about to speak out loud or draw a notification, and a diagnostic that
 * can delay or break that is worse than no diagnostic.
 */
export async function note(what: string, messageId?: string): Promise<void> {
  try {
    const events = await load();
    const next = [{ at: Date.now(), what, messageId }, ...events].slice(0, KEEP);
    cache = next;
    await SecureStore.setItemAsync(KEY, JSON.stringify(next));
  } catch {
    // A full disk or a locked store. The event is lost and nothing else is.
  }
}

export async function load(): Promise<NotificationEvent[]> {
  if (cache) return cache;
  try {
    const raw = await SecureStore.getItemAsync(KEY);
    cache = raw ? (JSON.parse(raw) as NotificationEvent[]) : [];
  } catch {
    cache = [];
  }
  return cache;
}

export async function clear(): Promise<void> {
  cache = [];
  try {
    await SecureStore.deleteItemAsync(KEY);
  } catch {
    // Nothing to do, and nothing depends on it.
  }
}

/** The most recent arrival, for "time since last push received". */
export function lastArrival(events: NotificationEvent[]): number | null {
  const arrival = events.find((event) => event.what.startsWith('push arrived'));
  return arrival?.at ?? null;
}
