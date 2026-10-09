/**
 * The password rules, checked against the server's.
 *
 * These live in `@toktok/contracts` and are tested from here because this is
 * the only jest runner in the repository — web has none. The subject is
 * shared code, not mobile code, and the numbers below are copied from
 * `Password` in `services/api/toktok/modules/auth/schemas.py`. When the
 * server's constraint moves, these are what fail.
 *
 * The point of client-side rules is courtesy, not security: the server
 * refuses a bad password whatever a client believes. Which makes being
 * *stricter* than the server the real hazard — a client that rejects a
 * password the server would accept gives no way to find out why.
 */

import {
  PASSWORD_MAX_LENGTH,
  PASSWORD_MIN_LENGTH,
  confirmationProblem,
  passwordProblem,
  passwordsReady,
} from '@toktok/contracts';

const ok = 'a-fine-passphrase';

describe('the limits agree with the server', () => {
  it('requires ten characters', () => {
    expect(PASSWORD_MIN_LENGTH).toBe(10);
  });

  it('allows a hundred and twenty-eight', () => {
    expect(PASSWORD_MAX_LENGTH).toBe(128);
  });
});

describe('passwordProblem', () => {
  it('says nothing about an untouched field', () => {
    // Every form starts here. A field that is red before it is typed in
    // teaches people to ignore red.
    expect(passwordProblem('')).toBeNull();
  });

  it('refuses one character short', () => {
    expect(passwordProblem('x'.repeat(PASSWORD_MIN_LENGTH - 1))).toBe('Use at least 10 characters.');
  });

  it('accepts exactly the minimum', () => {
    // Off by one here refuses a password the server would take, which is the
    // silent kind of wrong: nothing explains it.
    expect(passwordProblem('x'.repeat(PASSWORD_MIN_LENGTH))).toBeNull();
  });

  it('accepts exactly the maximum', () => {
    expect(passwordProblem('x'.repeat(PASSWORD_MAX_LENGTH))).toBeNull();
  });

  it('refuses one character over', () => {
    // Nobody types 129 by hand; a password manager generating a passphrase
    // does, and "too long" beats a 422 mentioning `body.password`.
    expect(passwordProblem('x'.repeat(PASSWORD_MAX_LENGTH + 1))).toBe(
      'Use at most 128 characters.',
    );
  });

  it.each([
    ['all lower case', 'abcdefghijkl'],
    ['no digits', 'correct horse battery'],
    ['no symbols', 'abcdefghij1'],
    ['spaces inside', 'a phrase i will remember'],
    ['leading and trailing spaces', '  abcdefghij  '],
    ['non-latin', 'సరైనపాస్‌వర్డ్ఇక్కడ'],
  ])('accepts %s, because the server does', (_label, password) => {
    // The server has no composition rules, deliberately — its own comment
    // says composition rules mostly teach people to write Password1!. A
    // client that adds them rejects valid input for an invented reason.
    expect(passwordProblem(password)).toBeNull();
  });

  it('counts the spaces rather than trimming them', () => {
    // A password is sent as typed, so the count that matters is the one the
    // server will see. Trimming here would pass a nine-character password as
    // eleven and produce a 422 the form said nothing about.
    expect(passwordProblem('  abc  ')).toBe('Use at least 10 characters.');
  });
});

describe('confirmationProblem', () => {
  it('says nothing until something is typed', () => {
    expect(confirmationProblem(ok, '')).toBeNull();
  });

  it('objects when they differ', () => {
    expect(confirmationProblem(ok, 'something-else')).toBe('Those passwords do not match.');
  });

  it('is satisfied when they are identical', () => {
    expect(confirmationProblem(ok, ok)).toBeNull();
  });

  it('is case sensitive', () => {
    expect(confirmationProblem('Passphrase-One', 'passphrase-one')).not.toBeNull();
  });

  it('does not trim before comparing', () => {
    // Accepting " hunter2 " for "hunter2" would confirm something other than
    // what is about to be sent, which is the only job this field has.
    expect(confirmationProblem('hunter2xxxx', ' hunter2xxxx ')).not.toBeNull();
  });

  it('notices a difference the eye would not', () => {
    expect(confirmationProblem('passphrase', 'passphrase ')).not.toBeNull();
  });
});

describe('passwordsReady', () => {
  it('is true for a matching pair that meets the rules', () => {
    expect(passwordsReady(ok, ok)).toBe(true);
  });

  it('is false for two empty boxes', () => {
    // The trap this exists for: both of the functions above stay quiet on an
    // empty string, so an untouched form has nothing *wrong* with it. Asking
    // "are there problems?" instead of this would let an empty registration
    // reach the server.
    expect(passwordProblem('')).toBeNull();
    expect(confirmationProblem('', '')).toBeNull();
    expect(passwordsReady('', '')).toBe(false);
  });

  it('is false when the confirmation is still empty', () => {
    expect(passwordsReady(ok, '')).toBe(false);
  });

  it('is false when they do not match', () => {
    expect(passwordsReady(ok, `${ok}!`)).toBe(false);
  });

  it('is false when both match but are too short', () => {
    expect(passwordsReady('short', 'short')).toBe(false);
  });

  it('is false when both match but are too long', () => {
    const long = 'x'.repeat(PASSWORD_MAX_LENGTH + 1);
    expect(passwordsReady(long, long)).toBe(false);
  });
});
