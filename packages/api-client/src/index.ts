/**
 * The typed HTTP client, shared by the web app and (later) the native apps.
 *
 * `schema.ts` is generated from the backend's OpenAPI document; this file is
 * the small hand-written layer around it — base URL, auth header, and the
 * error shape. Nothing here duplicates a request or response type.
 */
import createClient, { type Middleware } from 'openapi-fetch';

import type { paths } from './generated/schema';

// `components` carries the schema types (MessageOut, ConversationSummary, …)
// that callers build their own view models from.
export type { components, paths } from './generated/schema';

/** The one error body every endpoint returns (see `toktok.api.errors`). */
export interface ApiError {
  code: string;
  message: string;
}

/**
 * Endpoints that establish a session rather than requiring one.
 *
 * None of these read an Authorization header: sign-in and registration have
 * no token yet, and refresh authenticates with the refresh token in its body.
 * Attaching one would be merely pointless on web — but on native it was a
 * deadlock. `getAccessToken` there waits for the launch refresh to finish
 * before it answers, and the launch refresh is one of these requests: it
 * waited for the token, the token waited for it, and the app hung on the
 * splash screen for ever.
 *
 * Keyed on the schema path rather than the URL, so it cannot drift from the
 * generated routes: a renamed endpoint stops matching here and fails a
 * typecheck rather than silently losing its exemption.
 */
const SESSION_ESTABLISHING: ReadonlySet<string> = new Set<keyof paths>([
  '/v1/auth/login',
  '/v1/auth/register',
  '/v1/auth/refresh',
  '/v1/auth/password/reset',
  '/health',
]);

export interface CreateApiOptions {
  baseUrl: string;
  /**
   * Browsers must opt in to sending the refresh cookie cross-origin. Native
   * clients have no cookie jar we control and leave this alone.
   */
  credentials?: RequestCredentials;
  /**
   * Called before each request. Returning `null` sends the request
   * unauthenticated, which is correct for sign-in and health.
   */
  getAccessToken?: () => string | null | Promise<string | null>;
  /**
   * Invoked on a 401 so the caller can refresh and retry. Kept as a callback
   * rather than built in, because web stores the refresh token in a cookie
   * and native stores it in the keychain.
   */
  onUnauthorized?: () => void | Promise<void>;
}

export function createApi({
  baseUrl,
  credentials,
  getAccessToken,
  onUnauthorized,
}: CreateApiOptions) {
  const client = createClient<paths>({ baseUrl, credentials });

  const auth: Middleware = {
    async onRequest({ request, schemaPath }) {
      // Asked for *after* the exemption, never before: on native this call
      // blocks until the session is known, and the requests that establish
      // the session must not wait on their own result.
      if (SESSION_ESTABLISHING.has(schemaPath)) return request;

      const token = await getAccessToken?.();
      if (token) request.headers.set('Authorization', `Bearer ${token}`);
      return request;
    },
    async onResponse({ response }) {
      if (response.status === 401) await onUnauthorized?.();
      // Returns nothing, deliberately. This middleware *observes* the
      // response; it never replaces one. openapi-fetch reads any truthy
      // return as a replacement and asserts `instanceof Response` on it —
      // which is true in a browser and **false** under React Native's fetch
      // polyfill, where the constructor the check sees is not the one that
      // produced the object. Returning the response therefore threw
      // "onResponse: must return new Response() when modifying the
      // response" on every single request the Android app made, and the
      // rejection surfaced as "cannot reach Tok-Tok" — a successful 200
      // reported as a network failure.
      //
      // Web never noticed, which is exactly why this survived until the app
      // was first run on real hardware.
    },
  };

  client.use(auth);
  return client;
}

export type ApiClient = ReturnType<typeof createApi>;
