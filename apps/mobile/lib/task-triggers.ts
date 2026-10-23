/**
 * When a confirmed task should start reminding, as the confirm card offers it.
 *
 * The vocabulary mirrors `core/task_triggers.py`, deliberately as two small
 * files rather than a shared package: what has to match across the two
 * runtimes is the words, and a package for thirty lines buys indirection
 * rather than safety. The same arrangement the categories and the obligation
 * views already use.
 */

export type Trigger = 'none' | 'arrive' | 'leave' | 'time';

export const TRIGGERS: readonly Trigger[] = ['none', 'arrive', 'leave', 'time'] as const;

export const DEFAULT_TRIGGER: Trigger = 'none';

/** Whichever triggers are meaningless without somewhere to happen. */
export function needsPlace(trigger: Trigger): boolean {
  return trigger === 'arrive' || trigger === 'leave';
}

/** Whatever arrived, as something this module knows. */
export function triggerOf(raw: string | null | undefined): Trigger {
  return TRIGGERS.includes(raw as Trigger) ? (raw as Trigger) : DEFAULT_TRIGGER;
}

/**
 * What a chosen trigger says on the card, with the place named.
 *
 * The place's label rather than its id, and the label rather than "a place",
 * because "When I reach Home" is checkable at a glance and "When I arrive"
 * is not — somebody with a home and an office needs to see which one they
 * just picked.
 */
export function triggerLabel(trigger: Trigger, placeLabel: string | null): string {
  switch (trigger) {
    case 'none':
      return 'No reminder';
    case 'arrive':
      // "Near", not "when I reach".
      //
      // This said "When I reach Manikonda" and that is a promise the app is
      // in no position to keep. Android's geofencing delivered the same
      // crossing twice 52 seconds apart on the test device, and a fence
      // around a neighbourhood is 800 m wide — so "reach" is wrong by both
      // time and distance. The server says `when you are near` for the same
      // reason, in `core/named_places.py`, and these two have to agree.
      return placeLabel ? `When I am near ${placeLabel}` : 'When I get there';
    case 'leave':
      return placeLabel ? `When I leave ${placeLabel}` : 'When I leave';
    case 'time':
      return 'At the time it is due';
  }
}

/**
 * Whether this trigger can be offered at all, given what is available.
 *
 * Two things can make an option impossible, and both are worth hiding rather
 * than showing greyed out:
 *
 * - a place trigger with no saved places is a choice that leads nowhere, and
 *   the fix is on a different screen;
 * - a time trigger with no deadline has no time to fire at. The extraction
 *   only sets one when somebody actually said a time, and inventing one here
 *   would be inventing the deadline too.
 */
export function canOffer(
  trigger: Trigger,
  options: { placeCount: number; hasDeadline: boolean; namedPlace?: boolean },
): boolean {
  // A place trigger needs somewhere to fire, and there are now two ways to
  // have somewhere: a place already saved, or a place the task named that
  // can be looked up. `namedPlace` is the second, and without it a task
  // saying "near High-Tech City" could not be given a place trigger at all
  // on a phone with nothing saved yet.
  if (needsPlace(trigger)) return options.placeCount > 0 || options.namedPlace === true;
  if (trigger === 'time') return options.hasDeadline;
  return true;
}

/**
 * Whether a choice is complete enough to send.
 *
 * Mirrors `is_ready_to_confirm` on the server, which refuses the same
 * combinations — and the table refuses them too. Three checks of one rule,
 * each for a different reason: this one decides whether to enable a button.
 */
export function readyToConfirm(
  trigger: Trigger,
  options: { placeId: string | null; hasDeadline: boolean },
): boolean {
  if (needsPlace(trigger)) return options.placeId !== null;
  if (trigger === 'time') return options.hasDeadline;
  return true;
}
