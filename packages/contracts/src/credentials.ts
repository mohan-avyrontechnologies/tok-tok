/**
 * The password rules, in one place, because there are three copies of them.
 *
 * The server is the control: `Password` in
 * `services/api/toktok/modules/auth/schemas.py` is
 * `Annotated[str, Field(min_length=10, max_length=128)]`, and a request that
 * breaks it is refused whatever a client believes. What lives here is the
 * courtesy — telling somebody before they submit rather than after a round
 * trip — and the courtesy had drifted: web and mobile each declared their own
 * `10`, and neither knew about the 128.
 *
 * ## Why length and nothing else
 *
 * The server's own comment is worth repeating, because the obvious
 * "improvement" to this file is to add composition rules:
 *
 * > Length over composition rules: a 12-character passphrase beats an
 * > 8-character one with a symbol bolted on, and composition rules mostly
 * > teach people to write Password1!.
 *
 * So there is no uppercase rule, no digit rule and no symbol rule — not
 * because they were forgotten, but because requiring them here would reject
 * passwords the server is happy to accept. A client stricter than its server
 * is a client that refuses valid input for reasons it cannot explain.
 *
 * Nothing here trims. Leading and trailing spaces are part of a password and
 * the server stores what it is sent; quietly removing them on one platform
 * and not another is how an account becomes unsignable-into from a phone.
 */

/** `Password`'s `min_length`. */
export const PASSWORD_MIN_LENGTH = 10;

/**
 * `Password`'s `max_length`.
 *
 * Checked because it is cheap, not because anybody types 129 characters by
 * hand — a password manager generating a long passphrase will, and being told
 * "too long" beats a 422 whose message mentions `body.password`.
 */
export const PASSWORD_MAX_LENGTH = 128;

/**
 * Why this password cannot be used, or null if it can.
 *
 * Returns a finished sentence rather than a code: every caller does the same
 * thing with it, which is show it to the person who just typed it.
 *
 * An empty password is not a problem here. It is the state every form starts
 * in, and a field that is red before it has been touched teaches people to
 * ignore red. The submit button is what refuses an empty password, by staying
 * disabled.
 */
export function passwordProblem(password: string): string | null {
  if (password.length === 0) return null;
  if (password.length < PASSWORD_MIN_LENGTH) {
    return `Use at least ${PASSWORD_MIN_LENGTH} characters.`;
  }
  if (password.length > PASSWORD_MAX_LENGTH) {
    return `Use at most ${PASSWORD_MAX_LENGTH} characters.`;
  }
  return null;
}

/**
 * Why the confirmation does not stand, or null if it does.
 *
 * Silent until something has been typed into it, for the same reason as
 * above: a confirmation field is empty for as long as it takes to read the
 * one above, and marking it wrong during that time is noise.
 *
 * Compared exactly — no trim, no case folding. A confirmation that accepted
 * " hunter2 " for "hunter2" would be confirming something other than what
 * the server is about to be sent, which defeats the only purpose it has.
 */
export function confirmationProblem(password: string, confirmation: string): string | null {
  if (confirmation.length === 0) return null;
  if (confirmation !== password) return 'Those passwords do not match.';
  return null;
}

/**
 * Whether a password and its confirmation are ready to be submitted.
 *
 * Deliberately stricter than "no problems showing": both of the functions
 * above stay quiet on an empty string, so a form with two empty boxes has
 * nothing wrong with it and is still not ready. This is the question a submit
 * button should ask, and asking the other one is how an empty registration
 * reaches the server.
 */
export function passwordsReady(password: string, confirmation: string): boolean {
  return (
    password.length > 0 &&
    passwordProblem(password) === null &&
    confirmation === password
  );
}
