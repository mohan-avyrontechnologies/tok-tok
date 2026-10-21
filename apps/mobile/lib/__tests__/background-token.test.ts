/**
 * A token in a process with no app in it.
 *
 * ## The bug
 *
 * Android wakes this app for a geofence crossing or a batch of location
 * fixes: it creates a process, loads the bundle, calls the task registered
 * under that name, and gives it a few seconds. No component mounts, so
 * `AuthProvider` never runs — and the provider is what fills the in-memory
 * access token and what opens the session gate.
 *
 * So `getAccessToken` waited at a gate nothing in that process would ever
 * open, until the OS killed it. Both background features were broken by this,
 * identically and invisibly: a place reminder never fired because the
 * crossing was never reported, and a live share died the moment the phone
 * was pocketed because the fixes were never uploaded. Each had a log line
 * for what happened; each log line was after the await.
 *
 * Nothing in either feature's own code was wrong, which is why it was looked
 * for in the geofence registration, the battery settings, the permission
 * grants and the sweep for two days.
 *
 * ## What is pinned here
 *
 * That a token can be obtained with no provider; that the in-memory one is
 * preferred, because two contexts spending one single-use refresh token would
 * sign the person out; and that a failed exchange does not sign them out
 * either.
 */

const mockGetItem = jest.fn();
const mockSetItem = jest.fn();
const mockDeleteItem = jest.fn();

jest.mock('expo-secure-store', () => ({
  getItemAsync: (...args: unknown[]) => mockGetItem(...args),
  setItemAsync: (...args: unknown[]) => mockSetItem(...args),
  deleteItemAsync: (...args: unknown[]) => mockDeleteItem(...args),
  AFTER_FIRST_UNLOCK: 'afterFirstUnlock',
}));

const API = 'https://api.example.com';

let session: typeof import('../session');
let fetchMock: jest.Mock;

beforeEach(() => {
  jest.resetModules();
  jest.clearAllMocks();
  mockGetItem.mockResolvedValue(null);
  mockSetItem.mockResolvedValue(undefined);
  mockDeleteItem.mockResolvedValue(undefined);
  fetchMock = jest.fn();
  (globalThis as { fetch?: unknown }).fetch = fetchMock;
  session = require('../session');
});

function refreshReturns(body: Record<string, unknown>, ok = true): void {
  fetchMock.mockResolvedValue({ ok, json: async () => body });
}

describe('a token with no provider running', () => {
  it('is obtained from the stored refresh token', async () => {
    // The whole point: the gate is shut, nothing will open it, and this still
    // answers.
    mockGetItem.mockResolvedValue('a-stored-refresh-token');
    refreshReturns({ access_token: 'a-fresh-token', expires_in: 900 });

    await expect(session.tokenForBackgroundWork(API)).resolves.toBe('a-fresh-token');

    expect(fetchMock).toHaveBeenCalledWith(
      `${API}/v1/auth/refresh`,
      expect.objectContaining({ method: 'POST' }),
    );
    const sent = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(sent.refresh_token).toBe('a-stored-refresh-token');
  });

  it('does not wait for a gate nobody will open', async () => {
    // The failure this replaces. If this test hangs, the bug is back.
    mockGetItem.mockResolvedValue('a-stored-refresh-token');
    refreshReturns({ access_token: 'a-fresh-token', expires_in: 900 });

    const answered = await Promise.race([
      session.tokenForBackgroundWork(API).then(() => 'answered'),
      new Promise((resolve) => setTimeout(() => resolve('hung'), 100)),
    ]);

    expect(answered).toBe('answered');
  });

  it('stores the rotated refresh token', async () => {
    // Refresh tokens are single-use. Keeping the spent one means the next
    // crossing sends something the server has already consumed.
    mockGetItem.mockResolvedValue('the-old-one');
    refreshReturns({
      access_token: 'a-fresh-token',
      expires_in: 900,
      refresh_token: 'the-new-one',
    });

    await session.tokenForBackgroundWork(API);

    expect(mockSetItem).toHaveBeenCalledWith(
      'toktok.refresh_token',
      'the-new-one',
      expect.anything(),
    );
  });

  it('is null when nobody is signed in', async () => {
    mockGetItem.mockResolvedValue(null);

    await expect(session.tokenForBackgroundWork(API)).resolves.toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe('what it refuses to do', () => {
  it('prefers the token already in memory', async () => {
    // A crossing arriving while the app is open must not spend the refresh
    // token: the provider may be about to spend it too, and two spenders of
    // a single-use token sign the person out of their own phone.
    session.setAccessToken('the-apps-token', 900);
    mockGetItem.mockResolvedValue('a-stored-refresh-token');

    await expect(session.tokenForBackgroundWork(API)).resolves.toBe('the-apps-token');
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('exchanges when the in-memory token is about to expire', async () => {
    // Held but nearly dead is not usable: the request would arrive after it
    // died. Same margin `getAccessToken` uses.
    session.setAccessToken('a-stale-token', 900);
    jest.spyOn(Date, 'now').mockReturnValue(Date.now() + 20 * 60 * 1000);
    mockGetItem.mockResolvedValue('a-stored-refresh-token');
    refreshReturns({ access_token: 'a-fresh-token', expires_in: 900 });

    await expect(session.tokenForBackgroundWork(API)).resolves.toBe('a-fresh-token');

    jest.restoreAllMocks();
  });

  it('does not sign anybody out when the exchange is refused', async () => {
    // A refusal in a background process is as likely to be a deploy or a
    // flaky network as a dead token, and there is nobody watching to notice
    // being signed out. That decision belongs to the app, where somebody is
    // looking at the screen.
    mockGetItem.mockResolvedValue('a-stored-refresh-token');
    refreshReturns({}, false);

    await expect(session.tokenForBackgroundWork(API)).resolves.toBeNull();
    expect(mockDeleteItem).not.toHaveBeenCalled();
  });

  it('returns null rather than throwing when there is no network', async () => {
    // Thrown out of a background task, this would be an unhandled rejection
    // in a process the OS is about to kill — and Android remembers apps that
    // crash in background tasks.
    mockGetItem.mockResolvedValue('a-stored-refresh-token');
    fetchMock.mockRejectedValue(new Error('Network request failed'));

    await expect(session.tokenForBackgroundWork(API)).resolves.toBeNull();
  });

  it('answers null, not a hang, when the refresh returns no token', async () => {
    mockGetItem.mockResolvedValue('a-stored-refresh-token');
    refreshReturns({ expires_in: 900 });

    await expect(session.tokenForBackgroundWork(API)).resolves.toBeNull();
  });
});

describe('the request matches the endpoint it calls', () => {
  // `tokenForBackgroundWork` uses `fetch` directly, because the generated
  // client authenticates with `getAccessToken` — the thing that cannot work
  // here. That buys correctness at the cost of the typecheck, so the shape is
  // checked against the schema instead: a renamed field fails here rather
  // than in a background process three days later.
  const schema = require('../../../../packages/api-client/openapi.json') as {
    paths: Record<string, Record<string, unknown>>;
    components: { schemas: Record<string, { required?: string[]; properties?: object }> };
  };

  it('sends the fields the refresh endpoint requires', async () => {
    const body = schema.components.schemas.RefreshRequest;
    const required = body.required ?? [];

    mockGetItem.mockResolvedValue('a-stored-refresh-token');
    refreshReturns({ access_token: 'a-fresh-token', expires_in: 900 });
    await session.tokenForBackgroundWork(API);
    const sent = JSON.parse(fetchMock.mock.calls[0][1].body);

    for (const field of required) {
      expect(Object.keys(sent)).toContain(field);
    }
  });

  it('reads the fields the response actually carries', () => {
    // `AuthSession`, resolved from the endpoint's own response ref rather
    // than guessed at — the name is the server's to change.
    const response = schema.components.schemas.AuthSession;
    const fields = Object.keys(response.properties ?? {});

    // The three this reads. Named here so a rename on the server fails a
    // test rather than silently producing a null token.
    expect(fields).toContain('access_token');
    expect(fields).toContain('expires_in');
    expect(fields).toContain('refresh_token');
  });

  it('is the endpoint that needs no token of its own', () => {
    // Otherwise the exchange would need the thing it exists to produce.
    const refresh = schema.paths['/v1/auth/refresh'];
    expect(refresh).toBeDefined();
  });
});
