/**
 * How much room the keyboard is taking, and what to pad with.
 *
 * ## Why this exists rather than `KeyboardAvoidingView`
 *
 * The thread screen had `behavior={Platform.OS === 'ios' ? 'padding' :
 * undefined}`, and `undefined` is not a quiet default — read RN's
 * `KeyboardAvoidingView`: with no behavior it renders a plain `View` and
 * avoids nothing. On Android the lift was being left to the window, with
 * `android:windowSoftInputMode=adjustResize` resizing the app above the
 * keyboard.
 *
 * That stopped being true. Under edge-to-edge — on by default in this SDK,
 * and not optional — the window is the whole screen and the keyboard is an
 * inset drawn over it rather than something the window gets resized by. So
 * `adjustResize` had nothing left to resize, nothing else was listening, and
 * the composer stayed exactly where it was: behind the keyboard, with only
 * its top edge showing. You could type, and you could not read what you
 * typed.
 *
 * ## The arithmetic, which is the part that goes wrong
 *
 * Both of these are measured from the bottom of the screen, and only one of
 * them applies at a time:
 *
 * - `insets.bottom` — the gesture bar or navigation buttons. What the content
 *   must clear when the keyboard is **down**.
 * - the keyboard's own height — which, under edge-to-edge, already *includes*
 *   the navigation bar region, because the keyboard is drawn over it.
 *
 * So it is `Math.max` of the two, never the sum. Adding them leaves a
 * navigation-bar-sized band of nothing between the input and the keys, which
 * is the usual symptom of this being fixed carelessly.
 *
 * ## One mechanism, not two
 *
 * A screen uses this *or* `KeyboardAvoidingView`, never both — two things
 * each applying the full keyboard height is the same double-padding bug with
 * twice as much padding. The screens that still use `KeyboardAvoidingView`
 * with `behavior="height"` work, and are left alone.
 */
import { useEffect, useState } from 'react';
import { Keyboard, Platform } from 'react-native';

/**
 * The bottom padding content needs right now.
 *
 * Pure, so the rule can be tested without a keyboard, a screen or a phone —
 * which matters because the rule is the whole bug.
 *
 * ## `cleared`: what already sits below, and why it has to be subtracted
 *
 * The thread screen is a route in the tab navigator, so there is a tab bar
 * beneath the composer — `56 + insets.bottom` tall — and the navigator has
 * already inset the screen above it. The composer was then padding by
 * `insets.bottom` again, for an area the tab bar was clearing twice over,
 * which is the empty band between the message box and the tab bar.
 *
 * It matters with the keyboard up too, in the other direction. Under
 * edge-to-edge the window is not resized, so the tab bar stays at the bottom
 * of the screen *behind* the keyboard: the composer's own bottom edge is
 * already a tab bar's height clear of it, and padding by the full keyboard
 * height would push the input that far too high.
 *
 * So one subtraction covers both: clear whichever is taller, less whatever is
 * already clearing it.
 */
export function bottomInset(room: {
  keyboard: number;
  safeArea: number;
  /** How much is already cleared beneath this content. A tab bar, usually. */
  cleared?: number;
}): number {
  return Math.max(Math.max(room.keyboard, room.safeArea) - (room.cleared ?? 0), 0);
}

/**
 * The keyboard's height in points, or 0 when it is down.
 *
 * `will` events on iOS so the padding moves with the keyboard's own
 * animation, `did` events on Android where the `will` pair is not emitted.
 * The same split `KeyboardAvoidingView` makes internally, for the same
 * reason.
 */
export function useKeyboardHeight(): number {
  const [height, setHeight] = useState(0);

  useEffect(() => {
    const show = Platform.OS === 'ios' ? 'keyboardWillShow' : 'keyboardDidShow';
    const hide = Platform.OS === 'ios' ? 'keyboardWillHide' : 'keyboardDidHide';

    const subscriptions = [
      Keyboard.addListener(show, (event) => {
        setHeight(event.endCoordinates?.height ?? 0);
      }),
      Keyboard.addListener(hide, () => setHeight(0)),
    ];

    return () => subscriptions.forEach((subscription) => subscription.remove());
  }, []);

  return height;
}
