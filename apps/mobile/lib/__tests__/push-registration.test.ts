/**
 * The guard that skipped a registration nobody knew was skipped.
 *
 * One test per field in the payload, deliberately, because the bug these
 * replace is "a field was added to the payload and not to the comparison" —
 * and it has now happened twice in the same function. A new field without a
 * test here will pass every other test in the suite while quietly disabling
 * whatever it controls.
 */
import { shouldReregister } from '../push-registration';

const sent = { token: 'abc', hidden: false, speaks: false };

describe('shouldReregister', () => {
  it('skips an identical repeat', () => {
    // The whole reason the guard exists: a refresh every fourteen minutes
    // and on every foreground.
    expect(shouldReregister({ token: 'abc', hidden: false, speaks: false }, sent)).toBe(false);
  });

  it('sends when the token rotated', () => {
    expect(shouldReregister({ token: 'xyz', hidden: false, speaks: false }, sent)).toBe(true);
  });

  it('sends when the privacy preference changed', () => {
    expect(shouldReregister({ token: 'abc', hidden: true, speaks: false }, sent)).toBe(true);
  });

  it('sends when speaking aloud was turned on', () => {
    // The regression. This returned false, so the switch reported success
    // and the server was never told.
    expect(shouldReregister({ token: 'abc', hidden: false, speaks: true }, sent)).toBe(true);
  });

  it('sends when speaking aloud was turned back off', () => {
    expect(
      shouldReregister(
        { token: 'abc', hidden: false, speaks: false },
        { token: 'abc', hidden: false, speaks: true },
      ),
    ).toBe(true);
  });

  it('always sends the first registration of a process', () => {
    // What repairs a row the server pruned while this device was offline.
    expect(
      shouldReregister({ token: 'abc', hidden: false, speaks: false }, {
        token: null,
        hidden: false,
        speaks: null,
      }),
    ).toBe(true);
  });

  it('sends when the token is known but speaking has never been reported', () => {
    // The state an upgrade lands in: a token carried over, a field that did
    // not exist before. Treating "unknown" as `false` here would skip the
    // first registration of every phone whose answer is false.
    expect(
      shouldReregister({ token: 'abc', hidden: false, speaks: false }, {
        token: 'abc',
        hidden: false,
        speaks: null,
      }),
    ).toBe(true);
  });
});
