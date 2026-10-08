/**
 * Turning system events into words, on a phone.
 *
 * The server stores `{event: "members_added", actor_id, target_ids}` and never
 * a sentence — see `modules/conversations/system_events.py`, which says so in
 * its own words. Baking "Abhilash added Uday" in English on the server would
 * make it impossible to show that sentence in Telugu to a Telugu reader, which
 * is the whole point of this product. So the sentence is made here.
 *
 * ## Why this is localised when the rest of the app is not
 *
 * Every other string on this app is inline English; there is no i18n module
 * here, unlike the web. These sentences are the exception, and deliberately so:
 * a system message is *timeline content*, not chrome. It sits between two
 * people's messages and describes what happened to their conversation, so it
 * belongs in the language they read messages in — the same
 * `preferred_language` this app already uses to translate a message and to read
 * one aloud. Leaving it English-only would have been the one place where the
 * server's structured payload bought nothing.
 *
 * The three tables are duplicated from `apps/web/lib/system-messages.ts` rather
 * than shared. There is no shared UI-strings package yet; P6 introduces the
 * real localisation catalogue, and both copies collapse into it then. The shape
 * is kept identical so that move is mechanical.
 */
import type { Message } from './chat';

/** Looks up a display name, falling back to something sayable. */
type Name = (userId: string | undefined) => string;

interface Phrases {
  groupCreated: (actor: string, title: string) => string;
  membersAdded: (actor: string, targets: string) => string;
  memberRemoved: (actor: string, targets: string) => string;
  memberLeft: (actor: string) => string;
  memberJoined: (actor: string) => string;
  roleChanged: (actor: string, target: string, role: string) => string;
  ownershipTransferred: (actor: string | null, target: string) => string;
  titleChanged: (actor: string, title: string) => string;
  /** "A, B and C" — the joining word differs by language, so it lives here. */
  list: (names: string[]) => string;
}

const EN: Phrases = {
  groupCreated: (actor, title) => `${actor} created “${title}”`,
  membersAdded: (actor, targets) => `${actor} added ${targets}`,
  memberRemoved: (actor, targets) => `${actor} removed ${targets}`,
  memberLeft: (actor) => `${actor} left`,
  memberJoined: (actor) => `${actor} joined by invite link`,
  roleChanged: (actor, target, role) =>
    role === 'admin' ? `${actor} made ${target} an admin` : `${actor} removed ${target} as admin`,
  ownershipTransferred: (actor, target) =>
    actor ? `${actor} made ${target} the owner` : `${target} is now the owner`,
  titleChanged: (actor, title) => `${actor} renamed the group to “${title}”`,
  list: (names) =>
    names.length <= 1
      ? (names[0] ?? '')
      : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`,
};

const HI: Phrases = {
  groupCreated: (actor, title) => `${actor} ने “${title}” बनाया`,
  membersAdded: (actor, targets) => `${actor} ने ${targets} को जोड़ा`,
  memberRemoved: (actor, targets) => `${actor} ने ${targets} को हटाया`,
  memberLeft: (actor) => `${actor} ने समूह छोड़ा`,
  memberJoined: (actor) => `${actor} आमंत्रण लिंक से शामिल हुए`,
  roleChanged: (actor, target, role) =>
    role === 'admin'
      ? `${actor} ने ${target} को एडमिन बनाया`
      : `${actor} ने ${target} का एडमिन पद हटाया`,
  ownershipTransferred: (actor, target) =>
    actor ? `${actor} ने ${target} को स्वामी बनाया` : `${target} अब स्वामी हैं`,
  titleChanged: (actor, title) => `${actor} ने समूह का नाम “${title}” रखा`,
  list: (names) =>
    names.length <= 1
      ? (names[0] ?? '')
      : `${names.slice(0, -1).join(', ')} और ${names[names.length - 1]}`,
};

const TE: Phrases = {
  groupCreated: (actor, title) => `${actor} “${title}” సృష్టించారు`,
  membersAdded: (actor, targets) => `${actor} ${targets}ని చేర్చారు`,
  memberRemoved: (actor, targets) => `${actor} ${targets}ని తొలగించారు`,
  memberLeft: (actor) => `${actor} సమూహం నుండి వెళ్లారు`,
  memberJoined: (actor) => `${actor} ఆహ్వాన లింక్ ద్వారా చేరారు`,
  roleChanged: (actor, target, role) =>
    role === 'admin'
      ? `${actor} ${target}ని అడ్మిన్‌గా చేశారు`
      : `${actor} ${target} అడ్మిన్ హోదాను తొలగించారు`,
  ownershipTransferred: (actor, target) =>
    actor ? `${actor} ${target}ని యజమానిగా చేశారు` : `${target} ఇప్పుడు యజమాని`,
  titleChanged: (actor, title) => `${actor} సమూహం పేరును “${title}”గా మార్చారు`,
  list: (names) =>
    names.length <= 1
      ? (names[0] ?? '')
      : `${names.slice(0, -1).join(', ')} మరియు ${names[names.length - 1]}`,
};

const CATALOGUE: Record<string, Phrases> = { 'en-IN': EN, 'hi-IN': HI, 'te-IN': TE };

/** The structured payload the server writes onto `messages.meta`. */
interface SystemMeta {
  event?: string;
  actor_id?: string;
  target_ids?: string[];
  title?: string;
  role?: string;
}

export function renderSystemMessage(
  message: Pick<Message, 'meta'>,
  resolveName: Name,
  language: string,
): string {
  const phrases = CATALOGUE[language] ?? EN;
  const meta = (message.meta ?? {}) as SystemMeta;

  const actor = resolveName(meta.actor_id);
  const targets = phrases.list((meta.target_ids ?? []).map((id) => resolveName(id)));

  switch (meta.event) {
    case 'group_created':
      return phrases.groupCreated(actor, meta.title ?? '');
    case 'members_added':
      return phrases.membersAdded(actor, targets);
    case 'member_removed':
      return phrases.memberRemoved(actor, targets);
    case 'member_left':
      return phrases.memberLeft(actor);
    case 'member_joined_via_invite':
      return phrases.memberJoined(actor);
    case 'role_changed':
      return phrases.roleChanged(actor, targets, meta.role ?? 'member');
    case 'ownership_transferred':
      // The actor is absent when the server acted alone, which happens when an
      // owner leaves and the group would otherwise have nobody to manage it.
      return phrases.ownershipTransferred(meta.actor_id ? actor : null, targets);
    case 'title_changed':
      return phrases.titleChanged(actor, meta.title ?? '');
    default:
      // An event this build does not know about yet. An empty string means the
      // caller draws nothing, which beats showing somebody a raw event name.
      return '';
  }
}
