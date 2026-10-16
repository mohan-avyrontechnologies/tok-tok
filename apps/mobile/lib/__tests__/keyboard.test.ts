/**
 * The one rule that decides whether you can see what you are typing.
 *
 * `bottomInset` is four words of arithmetic and it had two ways to be wrong,
 * both of which have shipped in real apps:
 *
 * - using only the safe-area inset, which is what the thread screen did —
 *   correct while the window was being resized underneath it, and silently
 *   wrong the moment edge-to-edge stopped that happening;
 * - adding the two together, which is the usual over-correction and leaves a
 *   navigation-bar-sized band of nothing between the input and the keys.
 *
 * Testing it means the rule is stated once and checked, rather than being
 * re-derived in each of the five places that need it.
 */
import { bottomInset } from '@/lib/keyboard';

describe('bottomInset', () => {
  it('clears the gesture bar when the keyboard is down', () => {
    expect(bottomInset({ keyboard: 0, safeArea: 48 })).toBe(48);
  });

  it('clears the keyboard when it is up', () => {
    expect(bottomInset({ keyboard: 312, safeArea: 48 })).toBe(312);
  });

  it('does not add the two together', () => {
    // The keyboard is drawn over the navigation bar under edge-to-edge, so
    // its height already includes that strip. Adding them is the bug that
    // leaves the input floating well above the keys.
    expect(bottomInset({ keyboard: 312, safeArea: 48 })).not.toBe(360);
  });

  it('is zero on a phone with neither', () => {
    expect(bottomInset({ keyboard: 0, safeArea: 0 })).toBe(0);
  });

  it('still clears a keyboard shorter than the inset', () => {
    // A floating or split keyboard can report less than the gesture bar. The
    // content must clear whichever is taller, which is the whole point of
    // this not being "use the keyboard when it is up".
    expect(bottomInset({ keyboard: 20, safeArea: 48 })).toBe(48);
  });
});
