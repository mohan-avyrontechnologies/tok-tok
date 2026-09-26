/**
 * The launch deadlock, and the rule that makes it impossible.
 *
 * On native, `getAccessToken` does not answer until the launch refresh has
 * finished — that is the whole point of the gate, and it is what lets the app
 * open instantly instead of watching the network. But the launch refresh is
 * itself an API call, so when it waited at that gate it was waiting for its
 * own result. The app hung on the splash screen for ever, for every person
 * who was already signed in, and nothing threw or logged.
 *
 * `session.test.ts` tested the gate on its own and passed happily: it opens,
 * it releases waiters, it opens exactly once. None of that was wrong and none
 * of it could have caught this, because the bug lives in the one interaction
 * it did not model — a caller that has to get *through* the gate in order to
 * open it.
 *
 * So these tests drive the real client with a token that never arrives. A
 * request that hangs here is an app that hangs on a phone.
 */

import { createApi } from '@toktok/api-client';

/** A gate that is shut and never opens. */
const neverAnswers = () => new Promise<string | null>(() => {});

/** Resolves to `'hung'` if `promise` has not settled shortly. */
async function settleOrHang(promise: Promise<unknown>): Promise<unknown | 'hung'> {
  return Promise.race([
    promise,
    new Promise((resolve) => setTimeout(() => resolve('hung'), 50)),
  ]);
}

let sent: Request[];

beforeEach(() => {
  sent = [];
  global.fetch = jest.fn(async (input: unknown) => {
    sent.push(input as Request);
    return new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }) as unknown as typeof fetch;
});

function apiWithAClosedGate() {
  return createApi({ baseUrl: 'http://test', getAccessToken: neverAnswers });
}

describe('requests that establish a session', () => {
  it('refresh does not wait for the token it is fetching', async () => {
    // The exact deadlock. Before the fix this never settled.
    const result = await settleOrHang(
      apiWithAClosedGate().POST('/v1/auth/refresh', {
        body: { refresh_token: 'stored', platform: 'android' },
      }),
    );

    expect(result).not.toBe('hung');
  });

  it('signing in does not wait for a token nobody has yet', async () => {
    const result = await settleOrHang(
      apiWithAClosedGate().POST('/v1/auth/login', {
        body: { email: 'a@example.com', password: 'secret-enough', platform: 'android' },
      }),
    );

    expect(result).not.toBe('hung');
  });

  it('registering does not wait either', async () => {
    const result = await settleOrHang(
      apiWithAClosedGate().POST('/v1/auth/register', {
        body: {
          email: 'a@example.com',
          password: 'secret-enough',
          display_name: 'A',
          preferred_language: 'en-IN',
          platform: 'android',
        },
      }),
    );

    expect(result).not.toBe('hung');
  });

  it('sends no Authorization header, even when a token is available', async () => {
    // Not merely unnecessary — an access token on a sign-in request is a
    // stale credential being offered where a password is the credential.
    await createApi({
      baseUrl: 'http://test',
      getAccessToken: () => 'a-live-token',
    }).POST('/v1/auth/login', {
      body: { email: 'a@example.com', password: 'secret-enough', platform: 'android' },
    });

    expect(sent).toHaveLength(1);
    expect(sent[0].headers.get('Authorization')).toBeNull();
  });
});

describe('every other request', () => {
  it('still waits for the session, rather than going out unauthenticated', async () => {
    // The gate's actual job. A request that fired during launch without a
    // token would come back 401 and show an empty chat list to somebody who
    // is signed in — which is the failure the gate exists to prevent.
    const result = await settleOrHang(apiWithAClosedGate().GET('/v1/conversations'));

    expect(result).toBe('hung');
    expect(sent).toHaveLength(0);
  });

  it('carries the token once the session is known', async () => {
    await createApi({
      baseUrl: 'http://test',
      getAccessToken: () => 'a-live-token',
    }).GET('/v1/conversations');

    expect(sent[0].headers.get('Authorization')).toBe('Bearer a-live-token');
  });
});
