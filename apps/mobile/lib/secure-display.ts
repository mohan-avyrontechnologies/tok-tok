/**
 * Screens that should not be photographed, saying so for themselves.
 *
 * ## Why this exists
 *
 * Screenshots were blocked everywhere in Tok-Tok, on every phone with a PIN,
 * for the whole life of the app. Not a decision anybody took — a side effect.
 * `FLAG_SECURE` blanks the recents snapshot, which was wanted, and blocks
 * screenshots, which was not, and `expo-screen-capture` offers exactly one
 * switch for both. Turning it on permanently was the simplest way to get the
 * snapshot behaviour and it quietly took the screenshots with it.
 *
 * So the flag is now applied per moment (see `captureBlock` in `app-lock.ts`)
 * and this is the part a screen controls: an opt-in, counted, for content that
 * genuinely should not leave the phone as an image.
 *
 * ## Why a count and not a flag
 *
 * Screens overlap. A sheet opens over a screen, a modal over the sheet, and
 * React unmounts them in an order that is not the reverse of mounting when a
 * navigation happens mid-transition. A boolean set by the second and cleared
 * by the first leaves capture *allowed* while a protected screen is still up,
 * which is the failure that matters — the other direction only costs a
 * screenshot somebody can retake.
 *
 * ## Nothing is marked sensitive today
 *
 * Deliberately. The blanket block was removed because no screen in this app
 * had been judged to need it; inventing a list now would be making the same
 * decision again with less evidence. The mechanism is here so that when a
 * screen does need it — a document viewer, a one-time code — it is three
 * lines and not an argument about `FLAG_SECURE`.
 */
import { useEffect } from 'react';

/** How many mounted screens are currently asking for the block. */
let asking = 0;

type Listener = () => void;
const listeners = new Set<Listener>();

/** Whether any mounted screen has asked for capture to be blocked. */
export function captureIsSensitive(): boolean {
  return asking > 0;
}

/**
 * Be told when the answer changes.
 *
 * Returns the unsubscribe. The gate is the only subscriber and it needs to
 * re-render when a protected screen mounts, because the flag is applied from
 * its own effect — one place that talks to the native module, rather than
 * every screen racing to set and clear a global.
 */
export function onSensitiveChange(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function announce(): void {
  for (const listener of [...listeners]) listener();
}

/**
 * Block screen capture for as long as this component is mounted.
 *
 * ```ts
 * useSensitiveScreen();
 * ```
 *
 * The cleanup is what makes it safe to use without thinking: a screen that
 * unmounts on a back gesture, a crash boundary, or a tab switch releases its
 * claim either way, and the count cannot be left raised by a path somebody
 * forgot.
 */
export function useSensitiveScreen(active = true): void {
  useEffect(() => {
    if (!active) return undefined;
    asking += 1;
    announce();
    return () => {
      asking = Math.max(0, asking - 1);
      announce();
    };
  }, [active]);
}

/** Drop every claim. For tests, which share a module instance. */
export function resetSensitiveScreens(): void {
  asking = 0;
  announce();
}
