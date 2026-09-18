import { createApi, type ApiError } from '@toktok/api-client';

import { getAccessToken } from './session';

/**
 * The browser's API client.
 *
 * `credentials: 'include'` is what lets the httpOnly refresh cookie travel to
 * the API on a different origin during development. The server's CORS policy
 * names the allowed origins explicitly, so this cannot be abused by a page we
 * do not control.
 */
export const api = createApi({
  baseUrl: process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000',
  credentials: 'include',
  getAccessToken,
});

/**
 * Pull a human-readable message out of a failed response.
 *
 * The backend returns one error shape everywhere ({ code, message }), and
 * FastAPI's own validation failures return a `detail` array. Both are handled
 * here so no screen has to.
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
    if (first?.msg) {
      // Pydantic prefixes its messages; the user does not need to read
      // "Value error, " before the sentence that matters.
      return first.msg.replace(/^Value error,\s*/, '');
    }
  }

  return fallback;
}
