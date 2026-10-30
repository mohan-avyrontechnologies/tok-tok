/**
 * Phone-number equality — the TypeScript twin of the server's
 * `toktok/core/phone.py`, and deliberately a twin rather than an import.
 *
 * The never-record decision is made **on the phone at the moment of a
 * call**, when a round trip may be unaffordable or impossible, against a
 * cached copy of the server's list. Two implementations of one rule is a
 * known cost; the alternative — a device that must ask the network before
 * honouring "never record my lawyer" — is worse. The two test suites pin the
 * same cases on both sides so a drift fails loudly in CI rather than quietly
 * on a call.
 */

/**
 * How many trailing digits two numbers must share to be the same line.
 * Mirrors `SUFFIX_DIGITS` in `core/phone.py`, including the reasoning: ten
 * is the Indian subscriber number, and shorter suffixes collide between
 * strangers often enough to matter on a list whose job is "never".
 */
export const SUFFIX_DIGITS = 10;

/** Digits only, keeping one leading `+` — formatting is not identity. */
export function normaliseNumber(raw: string | null | undefined): string {
  if (!raw) return '';
  const stripped = raw.trim();
  const plus = stripped.startsWith('+') ? '+' : '';
  const digits = stripped.replace(/\D/g, '');
  return digits ? `${plus}${digits}` : '';
}

/**
 * Whether two spellings plausibly name the same line: exact after
 * normalisation, or equal on the last `SUFFIX_DIGITS` digits when both carry
 * at least that many. Empty matches nothing, including another empty — a
 * never-record entry with no number must not suppress recording of every
 * unidentified call.
 */
export function numbersMatch(
  a: string | null | undefined,
  b: string | null | undefined,
): boolean {
  const left = normaliseNumber(a);
  const right = normaliseNumber(b);
  if (!left || !right) return false;
  if (left === right) return true;
  const leftDigits = left.replace(/^\+/, '');
  const rightDigits = right.replace(/^\+/, '');
  if (leftDigits.length >= SUFFIX_DIGITS && rightDigits.length >= SUFFIX_DIGITS) {
    return leftDigits.slice(-SUFFIX_DIGITS) === rightDigits.slice(-SUFFIX_DIGITS);
  }
  return false;
}

/** Whether this number is on the cached never-record list. */
export function isOptedOut(
  number: string | null | undefined,
  optouts: ReadonlyArray<{ number: string }>,
): boolean {
  return optouts.some((entry) => numbersMatch(number, entry.number));
}
