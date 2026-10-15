/**
 * When the unlock prompt may be raised.
 *
 * This is the test for a bug that made the app unopenable, so it is worth
 * being explicit about the mechanism: Android's biometric prompt needs a
 * resumed activity, the gate asked for one the moment it decided the app was
 * locked, and reopening straight off the keyguard is the case where those two
 * disagree. The prompt was never shown and never answered, the pending flag
 * never cleared, and the Unlock button spun for ever while its own re-entry
 * guard swallowed every tap.
 */
import { canPromptNow } from '../app-lock';

describe('canPromptNow', () => {
  it('asks when the app is locked and fully resumed', () => {
    expect(canPromptNow({ gate: 'locked', appState: 'active', asking: false })).toBe(true);
  });

  it('does not ask a half-resumed activity, which is the hang', () => {
    // The phone has just been unlocked and the window is still being handed
    // back. This is the exact state that produced the forever-spinner.
    expect(canPromptNow({ gate: 'locked', appState: 'inactive', asking: false })).toBe(false);
  });

  it('does not ask a backgrounded app', () => {
    expect(canPromptNow({ gate: 'locked', appState: 'background', asking: false })).toBe(false);
  });

  it('does not stack a second prompt on a pending one', () => {
    // The platform rejects a concurrent request, and the rejection looks
    // nothing like the original problem.
    expect(canPromptNow({ gate: 'locked', appState: 'active', asking: true })).toBe(false);
  });

  it('does not ask when the gate does not want one', () => {
    for (const gate of ['open', 'checking', 'unavailable'] as const) {
      expect(canPromptNow({ gate, appState: 'active', asking: false })).toBe(false);
    }
  });

  it('treats an unknown app state as not ready', () => {
    // React Native has reported states this app has never heard of. Refusing
    // is the safe direction: a prompt that is not raised leaves a button to
    // tap, and a prompt that hangs leaves nothing.
    expect(canPromptNow({ gate: 'locked', appState: 'extension', asking: false })).toBe(false);
  });
});
