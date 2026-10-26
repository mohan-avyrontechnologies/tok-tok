/**
 * Whether a notification can actually reach this person, checked one thing
 * at a time.
 *
 * ## Why a screen instead of a logcat
 *
 * Five separate investigations into "it was silent" began with a USB cable.
 * Each one came down to a single setting or a single piece of state, and in
 * every case the app knew — or could have known — and said nothing: a
 * permission that was never requested, a channel whose sound Android had
 * frozen, a battery manager that had put the app to sleep, a push token the
 * server had pruned.
 *
 * So the app asks the questions itself and shows the answers. The point is
 * not to be clever about it: the value is entirely in being able to see all
 * of them at once, in the state Android actually holds rather than the state
 * the app believes it asked for.
 *
 * ## What this can and cannot read, stated rather than implied
 *
 * Readable from JavaScript, so it is graded red or green honestly:
 *
 * - the notification permission, and the importance Android assigned it;
 * - Do Not Disturb, via the interruption filter on that same answer;
 * - every channel as Android holds it — importance and whether it has a
 *   sound — which matters because a channel's settings freeze at creation
 *   and cannot be raised afterwards by any amount of code;
 * - background location, which place reminders cannot work without;
 * - the push token and when it was last accepted;
 * - when a notification was last actually received.
 *
 * **Not readable without native code**, and therefore shown as "check this
 * yourself" with a route to the right screen rather than as a false green:
 *
 * - the notification volume, which has no API in this SDK;
 * - battery optimisation — Samsung's "Unrestricted" — which needs
 *   `PowerManager.isIgnoringBatteryOptimizations`, a native call.
 *
 * Those two are the honest limit of an over-the-air fix. Guessing at them
 * would be worse than leaving them amber: a green beside a setting that is
 * in fact strangling the app is exactly how three days went into the
 * announcement bug.
 */
import type { LocationGrant } from './location/permissions';

/** How a check came out. */
export type Verdict = 'ok' | 'bad' | 'unknown';

export interface Check {
  key: string;
  label: string;
  verdict: Verdict;
  /** What is true, in a sentence. Shown under the label. */
  detail: string;
  /** What to do about it, when there is something. */
  fix?: string;
}

/**
 * Android's importance levels, as `expo-notifications` reports them.
 *
 * Named here rather than imported so the grading below can be tested
 * without the native module present.
 */
export const IMPORTANCE = {
  UNKNOWN: -1000,
  UNSPECIFIED: -1000,
  NONE: 0,
  MIN: 1,
  LOW: 2,
  DEFAULT: 3,
  HIGH: 4,
  MAX: 5,
} as const;

/** Android's `INTERRUPTION_FILTER_*`, which is how Do Not Disturb shows up. */
export const FILTER = {
  ALL: 1,
  PRIORITY: 2,
  NONE: 3,
  ALARMS: 4,
} as const;

export interface ChannelState {
  id: string;
  importance: number;
  /** `null` means Android holds no sound for this channel: it is silent. */
  sound: 'default' | 'custom' | null;
  bypassDnd: boolean;
}

/** What a channel has to be for a message on it to be heard. */
export interface ChannelExpectation {
  id: string;
  label: string;
  /** Below this it will not make a sound worth the name. */
  importance: number;
  /** Whether this channel is supposed to be audible at all. */
  audible: boolean;
}

/**
 * Grade one channel against what it was created to be.
 *
 * The check that matters most and is least obvious: **a channel's settings
 * freeze when it is created.** Lowering its importance, or turning its sound
 * off, is a decision the person or the system made afterwards, and no amount
 * of code can raise it again — the only repair is a new channel id, which
 * means a new app version. An app that cannot see this difference will keep
 * sending notifications to a channel that has been muted for a month and
 * reporting success every time.
 */
export function gradeChannel(
  expected: ChannelExpectation,
  actual: ChannelState | undefined,
): Check {
  if (!actual) {
    return {
      key: `channel:${expected.id}`,
      label: expected.label,
      verdict: 'bad',
      detail: 'This channel does not exist on this phone yet.',
      fix: 'Open Tok-Tok once with notifications allowed; it creates its channels on launch.',
    };
  }

  if (expected.audible && actual.sound === null) {
    return {
      key: `channel:${expected.id}`,
      label: expected.label,
      verdict: 'bad',
      detail: 'Android has no sound set for this channel, so it arrives silently.',
      fix: 'Turn its sound back on in Android settings → Notifications → Tok-Tok.',
    };
  }

  if (actual.importance < expected.importance) {
    return {
      key: `channel:${expected.id}`,
      label: expected.label,
      verdict: 'bad',
      detail: `Android has this channel at importance ${actual.importance}, below the ${expected.importance} it was created with. A channel cannot be raised again by the app.`,
      fix: 'Raise it in Android settings → Notifications → Tok-Tok, or reinstall to get a fresh channel.',
    };
  }

  return {
    key: `channel:${expected.id}`,
    label: expected.label,
    verdict: 'ok',
    detail: `Importance ${actual.importance}${actual.sound ? ', with a sound' : ''}.`,
  };
}

/** The permission, and the importance Android gave the app as a whole. */
export function gradePermission(input: {
  granted: boolean;
  importance?: number;
}): Check {
  if (!input.granted) {
    return {
      key: 'permission',
      label: 'Notification permission',
      verdict: 'bad',
      detail: 'Tok-Tok is not allowed to post notifications.',
      fix: 'Allow notifications for Tok-Tok.',
    };
  }
  if (input.importance !== undefined && input.importance <= IMPORTANCE.LOW) {
    return {
      key: 'permission',
      label: 'Notification permission',
      verdict: 'bad',
      detail: 'Allowed, but Android has notifications at an importance that makes no sound.',
      fix: 'Raise Tok-Tok’s notification importance in Android settings.',
    };
  }
  return {
    key: 'permission',
    label: 'Notification permission',
    verdict: 'ok',
    detail: 'Allowed.',
  };
}

/** Do Not Disturb, read off the permission answer. */
export function gradeDoNotDisturb(filter: number | undefined): Check {
  if (filter === undefined) {
    return {
      key: 'dnd',
      label: 'Do Not Disturb',
      verdict: 'unknown',
      detail: 'This phone did not say.',
    };
  }
  if (filter === FILTER.ALL) {
    return { key: 'dnd', label: 'Do Not Disturb', verdict: 'ok', detail: 'Off.' };
  }
  const what =
    filter === FILTER.NONE
      ? 'On, silencing everything.'
      : filter === FILTER.ALARMS
        ? 'On, alarms only.'
        : 'On, priority only — Tok-Tok is silenced unless you have allowed it.';
  return {
    key: 'dnd',
    label: 'Do Not Disturb',
    verdict: 'bad',
    detail: what,
    fix: 'Turn Do Not Disturb off, or allow Tok-Tok as a priority app.',
  };
}

/** Background location, which a place reminder cannot fire without. */
export function gradeBackgroundLocation(grant: LocationGrant): Check {
  if (grant === 'always') {
    return {
      key: 'background-location',
      label: 'Background location',
      verdict: 'ok',
      detail: 'Allowed all the time, so place reminders can fire.',
    };
  }
  return {
    key: 'background-location',
    label: 'Background location',
    verdict: 'bad',
    detail:
      grant === 'whenInUse'
        ? 'Only while using the app, so a place reminder can never fire.'
        : 'Not allowed, so a place reminder can never fire.',
    fix: 'Set location to “Allow all the time” for Tok-Tok.',
  };
}

/**
 * How many places Android is currently watching for this phone.
 *
 * A number, and that is the point: "Background location: allowed" says the
 * app *could* watch places and says nothing about whether it is. The two come
 * apart in exactly the situation place reminders fail in — a reboot or a
 * force-stop drops Android's geofence list, and the permission check stays
 * green throughout.
 *
 * `watching` is what `syncFences` returned: a count, or -1 for "could not
 * find out" — offline, or the platform refused the registration. Zero is two
 * different answers and the grant tells them apart: nothing to watch, or
 * nothing watched because it is not allowed to. Graded here rather than left
 * to the reader, because "Watching 0 places" beside a green permission row
 * reads as working.
 */
export function gradeWatchedPlaces(watching: number, grant: LocationGrant): Check {
  const label = 'Watching places';
  if (watching < 0) {
    return {
      key: 'watched-places',
      label,
      verdict: 'bad',
      detail: 'Could not find out — the list of places did not load.',
      fix: 'Check the connection and open this screen again.',
    };
  }
  if (grant !== 'always') {
    // The permission row above says this too. Said again here because the
    // consequence is the part people do not join up: the reminder will not
    // arrive, and no other row on this screen says so in those words.
    return {
      key: 'watched-places',
      label,
      verdict: 'bad',
      detail: 'Watching nowhere, because background location is not allowed.',
      fix: 'Set location to “Allow all the time” for Tok-Tok.',
    };
  }
  if (watching === 0) {
    // Not a fault. Most people have no place-triggered task, and a warning
    // about a feature nobody is using teaches people to ignore this screen.
    return {
      key: 'watched-places',
      label,
      verdict: 'ok',
      detail: 'Watching 0 places — no task is waiting at one.',
    };
  }
  return {
    key: 'watched-places',
    label,
    verdict: 'ok',
    detail: `Watching ${watching} ${watching === 1 ? 'place' : 'places'}.`,
  };
}

/** How old a push token may be before it is worth re-registering. */
export const TOKEN_STALE_AFTER_MS = 7 * 24 * 60 * 60 * 1000;

export function gradeToken(input: { registeredAt: number | null; now: number }): Check {
  if (input.registeredAt === null) {
    return {
      key: 'token',
      label: 'Push token',
      verdict: 'bad',
      detail: 'This phone has not registered for push notifications.',
      fix: 'Tap to register. If that fails, sign out and in again.',
    };
  }
  const age = input.now - input.registeredAt;
  if (age > TOKEN_STALE_AFTER_MS) {
    return {
      key: 'token',
      label: 'Push token',
      verdict: 'bad',
      detail: `Last accepted ${describeAge(age)} ago. Firebase replaces tokens without warning.`,
      fix: 'Tap to register again.',
    };
  }
  return {
    key: 'token',
    label: 'Push token',
    verdict: 'ok',
    detail: `Registered, last accepted ${describeAge(age)} ago.`,
  };
}

/**
 * When a notification was last actually received by this phone.
 *
 * Not graded red on its own, and that is deliberate: a quiet day is not a
 * fault, and a red beside "no notifications for a week" would cry wolf at
 * everybody who was simply not messaged. It is here because it is the one
 * number that tells you whether the whole path works at all, and it answers
 * it in a way nothing else on this screen can.
 */
export function describeLastPush(input: { at: number | null; now: number }): Check {
  if (input.at === null) {
    return {
      key: 'last-push',
      label: 'Last notification received',
      verdict: 'unknown',
      detail: 'None recorded on this phone yet.',
    };
  }
  return {
    key: 'last-push',
    label: 'Last notification received',
    verdict: 'ok',
    detail: `${describeAge(input.now - input.at)} ago.`,
  };
}

/** The two things no JavaScript on this phone can read. */
export function unreadableChecks(): Check[] {
  return [
    {
      key: 'battery',
      label: 'Battery optimisation',
      verdict: 'unknown',
      detail:
        'This cannot be read without native code, so Tok-Tok will not guess. On Samsung it must say “Unrestricted”, or Android will stop delivering while the app sleeps.',
      fix: 'Check Battery → Tok-Tok reads “Unrestricted”.',
    },
    {
      key: 'volume',
      label: 'Notification volume',
      verdict: 'unknown',
      detail:
        'Android keeps a separate volume for notifications and does not expose it to apps. A notification on a working channel is still silent at zero.',
      fix: 'Check the notification slider under Sounds and vibration → Volume.',
    },
  ];
}

export function describeAge(ms: number): string {
  const seconds = Math.max(0, Math.round(ms / 1000));
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours}h`;
  return `${Math.round(hours / 24)} days`;
}

/** Whether anything on the screen needs attention. */
export function worstOf(checks: Check[]): Verdict {
  if (checks.some((check) => check.verdict === 'bad')) return 'bad';
  if (checks.some((check) => check.verdict === 'unknown')) return 'unknown';
  return 'ok';
}
