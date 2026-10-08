/**
 * Reading a join code off a deep link, and holding it across sign-in.
 *
 * Worth testing without a device because every failure mode is one somebody
 * hits on their first ever use of the app: an invite link is frequently the
 * *first* thing a new person taps, so a parser that mishandles the custom
 * scheme turns the introduction to Tok-Tok into a blank screen.
 */

import { clear, isWaiting, joinCodeFrom, remember, take } from '../pending-join';

describe('joinCodeFrom', () => {
  it('reads the app scheme', () => {
    expect(joinCodeFrom('toktok://join/AbC-123_xyz')).toBe('AbC-123_xyz');
  });

  it('reads the scheme written with three slashes', () => {
    // Expo emits `scheme:///path` in some launch paths, and Android's own
    // intent plumbing is not consistent about it either.
    expect(joinCodeFrom('toktok:///join/AbC123')).toBe('AbC123');
  });

  it('reads an https link, so a web invite page could share this parser', () => {
    expect(joinCodeFrom('https://toktok.example.com/join/AbC123')).toBe('AbC123');
  });

  it('ignores a query string', () => {
    // A code is base64url; keeping `?from=sms` would make it unusable.
    expect(joinCodeFrom('toktok://join/AbC123?from=sms')).toBe('AbC123');
  });

  it('ignores a fragment', () => {
    expect(joinCodeFrom('toktok://join/AbC123#anything')).toBe('AbC123');
  });

  it('tolerates a trailing slash', () => {
    expect(joinCodeFrom('toktok://join/AbC123/')).toBe('AbC123');
  });

  it('finds the code when the path is nested', () => {
    expect(joinCodeFrom('https://host/app/join/AbC123')).toBe('AbC123');
  });

  it('reads the Expo Go form, which is what createURL emits in development', () => {
    // `exp://<host>:<port>/--/<path>`. Getting this wrong would mean the deep
    // link only ever worked in a release build, which is the one place it is
    // hardest to notice is broken.
    expect(joinCodeFrom('exp://192.168.1.5:8081/--/join/AbC123')).toBe('AbC123');
  });

  it.each([
    ['a link that is not a join link', 'toktok://thread/01ABC'],
    ['join with no code after it', 'toktok://join'],
    ['join with an empty segment', 'toktok://join/'],
    ['nothing', ''],
    ['null', null],
    ['undefined', undefined],
  ])('returns null for %s', (_label, url) => {
    expect(joinCodeFrom(url)).toBeNull();
  });

  it('refuses a code with characters the server would never mint', () => {
    // `secrets.token_urlsafe` is base64url. Anything else is somebody poking at
    // the app, and should not become a request.
    expect(joinCodeFrom('toktok://join/../../etc/passwd')).toBeNull();
    expect(joinCodeFrom('toktok://join/has spaces')).toBeNull();
    expect(joinCodeFrom('toktok://join/<script>')).toBeNull();
  });
});

describe('holding a code across the sign-in redirect', () => {
  beforeEach(() => clear());

  it('starts with nothing waiting', () => {
    expect(isWaiting()).toBe(false);
    expect(take()).toBeNull();
  });

  it('hands back what it was given', () => {
    remember('AbC123');
    expect(isWaiting()).toBe(true);
    expect(take()).toBe('AbC123');
  });

  it('clears on read, so the navigator cannot loop', () => {
    // The consuming effect re-runs on every status change. A code that stayed
    // put would send the person back to the join screen each time.
    remember('AbC123');
    expect(take()).toBe('AbC123');
    expect(take()).toBeNull();
    expect(isWaiting()).toBe(false);
  });

  it('keeps only the most recent code', () => {
    // Two invites tapped in a row: the second is the one they meant.
    remember('first');
    remember('second');
    expect(take()).toBe('second');
  });

  it('can be forgotten without being used', () => {
    remember('AbC123');
    clear();
    expect(isWaiting()).toBe(false);
  });
});
