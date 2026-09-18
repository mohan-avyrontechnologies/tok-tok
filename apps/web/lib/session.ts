/**
 * The access token lives here, in a module variable — never in localStorage
 * or a readable cookie.
 *
 * It is short-lived (15 minutes) and the long-lived refresh token is an
 * httpOnly cookie the page cannot read, so a script injected into this page
 * can do damage while it runs but cannot walk away with a durable session.
 * Closing the tab discards the access token; reopening silently refreshes.
 *
 * Kept in its own module so `api.ts` and the auth store can both reach it
 * without importing each other.
 */
let accessToken: string | null = null;

export function getAccessToken(): string | null {
  return accessToken;
}

export function setAccessToken(token: string | null): void {
  accessToken = token;
}
