import { createApi } from '@toktok/api-client';

/**
 * The browser's API client.
 *
 * Token handling is a callback rather than something this module owns,
 * because P1 introduces the auth store and this file should not need to
 * change when it does.
 */
export const api = createApi({
  baseUrl: process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000',
  getAccessToken: () => null,
});
