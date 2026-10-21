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

  describe('when something below already clears the bottom', () => {
    // The thread screen sits in the tab navigator, so a 56pt bar plus the
    // gesture inset is beneath the composer and the navigator has already
    // inset the screen above it. Padding for the gesture area again is the
    // empty band between the message box and the tab bar.
    const TAB_BAR = 56 + 48;

    it('adds nothing when the bar already covers the gesture area', () => {
      expect(bottomInset({ keyboard: 0, safeArea: 48, cleared: TAB_BAR })).toBe(0);
    });

    it('clears only the part of the keyboard the bar does not', () => {
      // Under edge-to-edge the window is not resized, so the bar stays at the
      // bottom of the screen behind the keyboard: the composer is already a
      // bar's height clear of it. Padding by the full height would lift the
      // input that much too high — the same bug in the other direction.
      expect(bottomInset({ keyboard: 312, safeArea: 48, cleared: TAB_BAR })).toBe(208);
    });

    it('never goes negative', () => {
      // A keyboard shorter than the bar, which a floating one can be.
      expect(bottomInset({ keyboard: 40, safeArea: 48, cleared: TAB_BAR })).toBe(0);
    });

    it('behaves as before when nothing is below', () => {
      // The notes and document screens, where the content reaches the
      // bottom of the screen itself.
      expect(bottomInset({ keyboard: 0, safeArea: 48 })).toBe(48);
      expect(bottomInset({ keyboard: 312, safeArea: 48 })).toBe(312);
    });
  });

  it('still clears a keyboard shorter than the inset', () => {
    // A floating or split keyboard can report less than the gesture bar. The
    // content must clear whichever is taller, which is the whole point of
    // this not being "use the keyboard when it is up".
    expect(bottomInset({ keyboard: 20, safeArea: 48 })).toBe(48);
  });
});
