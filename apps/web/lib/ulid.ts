/**
 * Client-side ULID.
 *
 * The client mints a message id *before* sending and reuses it on every
 * retry. That is what makes send idempotent over a flaky connection, and what
 * lets the optimistic bubble on screen be matched to the confirmed message
 * that arrives back.
 *
 * Hand-written rather than pulled from a package: it is twenty lines, and the
 * encoding has to match the server's ULID exactly.
 */

// Crockford base32 — no I, L, O or U, so a transcribed id cannot be misread.
const ALPHABET = '0123456789ABCDEFGHJKMNPQRSTVWXYZ';
const TIME_LENGTH = 10;
const RANDOM_LENGTH = 16;

function encodeTime(now: number): string {
  let out = '';
  let value = now;
  for (let i = TIME_LENGTH - 1; i >= 0; i -= 1) {
    out = ALPHABET[value % 32] + out;
    value = Math.floor(value / 32);
  }
  return out;
}

function encodeRandom(): string {
  const bytes = new Uint8Array(RANDOM_LENGTH);
  crypto.getRandomValues(bytes);
  let out = '';
  for (const byte of bytes) {
    // Mask to 5 bits: the alphabet is 32 characters, and using the raw byte
    // would index out of range.
    out += ALPHABET[byte & 0x1f];
  }
  return out;
}

export function newId(): string {
  return encodeTime(Date.now()) + encodeRandom();
}
