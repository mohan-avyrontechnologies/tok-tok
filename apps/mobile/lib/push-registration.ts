/**
 * Whether what this phone would tell the server differs from what it already
 * told it.
 *
 * Pure, and its own file, because this is the decision that silenced the
 * feature twice over and both times invisibly.
 *
 * The guard exists for a good reason: `applySession` re-registers on every
 * token refresh — roughly every fourteen minutes, and again each time the app
 * is foregrounded — and re-sending an unchanged payload that often is a
 * request for nothing.
 *
 * The failure is in what counts as "unchanged". It compared the token and the
 * privacy flag, and a third field had been added to the payload without being
 * added here. So turning on "say the whole line with my name" called
 * `register`, matched the guard, and returned success having sent nothing at
 * all. The switch did nothing, and the only evidence — a device row still
 * reading `speaks_natively = false` — looked like the phone being incapable
 * rather than like a message that was never sent.
 *
 * Which is the second time the same shape of bug landed here: the comment
 * above `currentPrivacy` records it happening for the privacy flag first.
 * Hence a named function with a test per field, so the next field added to
 * the payload fails a test instead of a feature.
 */

/** What the phone would send. `null` means not yet known this process. */
export interface Registration {
  token: string;
  hidden: boolean;
  speaks: boolean;
}

export interface LastSent {
  token: string | null;
  hidden: boolean;
  speaks: boolean | null;
}

/**
 * True when the server has to be told.
 *
 * Errs towards sending. A redundant registration costs one request; a skipped
 * one costs the feature, with nothing anywhere saying why.
 */
export function shouldReregister(next: Registration, last: LastSent): boolean {
  // Nothing has been sent this process. Always send — this is what repairs a
  // row the server pruned while the device was unreachable, and it is why
  // `speaks` and `token` are nullable rather than defaulted.
  if (last.token === null || last.speaks === null) return true;

  return (
    next.token !== last.token || next.hidden !== last.hidden || next.speaks !== last.speaks
  );
}
