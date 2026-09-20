/**
 * The id the server will accept, and the retry will reuse.
 *
 * `is_valid_id` on the server checks length and alphabet, so a client that
 * mints a malformed id gets a validation error on every send — which would
 * look like "messages do not send" rather than like a bad id.
 */
jest.mock('expo-crypto', () => ({
  // Deterministic bytes: the encoding is what is under test, not the entropy.
  getRandomValues: (array: Uint8Array) => {
    for (let i = 0; i < array.length; i += 1) array[i] = i * 7;
    return array;
  },
}));

import { newId } from '../ulid';

const CROCKFORD = /^[0-9ABCDEFGHJKMNPQRSTVWXYZ]+$/;

describe('newId', () => {
  it('is 26 characters, like the server\'s ULID', () => {
    expect(newId()).toHaveLength(26);
  });

  it('uses only Crockford base32 — no I, L, O or U', () => {
    const id = newId();
    expect(id).toMatch(CROCKFORD);
    expect(id).not.toMatch(/[ILOU]/);
  });

  it('sorts lexicographically by time', async () => {
    // The timestamp prefix is what makes ids sortable, which is what lets
    // two messages minted in the same second still order correctly.
    const first = newId();
    await new Promise((resolve) => setTimeout(resolve, 2));
    const second = newId();

    expect(first < second).toBe(true);
  });

  it('encodes the random section within the alphabet even for high bytes', () => {
    // Bytes above 31 must be masked to five bits; without the mask they
    // index past the end of the alphabet and produce `undefined`.
    expect(newId()).not.toContain('undefined');
  });
});
