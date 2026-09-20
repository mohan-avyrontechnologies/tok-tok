/**
 * The device's API client.
 *
 * `createApi` is the same factory the web app calls — the request and response
 * types come from the generated OpenAPI schema, so a field renamed on the
 * server breaks this build too. The only differences are native ones: no
 * `credentials` (there is no cookie jar to send), and the token comes from the
 * in-memory session rather than a browser-managed one.
 */
import { createApi, type ApiError } from '@toktok/api-client';

import { API_URL } from './config';
import { getAccessToken } from './session';

export const api = createApi({
  baseUrl: API_URL,
  getAccessToken,
});

/**
 * Pull a human-readable sentence out of a failed response.
 *
 * Deliberately identical in behaviour to the web app's helper: the backend
 * returns one error shape everywhere ({ code, message }) and FastAPI's own
 * validation failures return a `detail` array, so both are unwrapped here and
 * no screen has to know the difference.
 */
export function errorMessage(error: unknown, fallback = 'Something went wrong.'): string {
  if (!error || typeof error !== 'object') return fallback;

  const body = error as Partial<ApiError> & {
    detail?: Array<{ msg?: string; loc?: unknown[] }> | string;
  };

  if (typeof body.message === 'string') return body.message;
  if (typeof body.detail === 'string') return body.detail;

  if (Array.isArray(body.detail) && body.detail.length > 0) {
    const first = body.detail[0];
    // Pydantic prefixes its messages; nobody needs to read "Value error, "
    // before the sentence that matters.
    if (first?.msg) return first.msg.replace(/^Value error,\s*/, '');
  }

  return fallback;
}

/** Shown when fetch rejects outright, so the message names a cause worth checking. */
export const UNREACHABLE =
  'Cannot reach Tok-Tok. Check your connection, and that the API address is right for this device.';
