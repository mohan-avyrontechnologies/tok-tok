/**
 * The launch gate.
 *
 * One property, and it is the one that can take the whole app down: the gate
 * must always open. Requests wait on it, so a path that forgets to open it
 * does not fail — it hangs, silently, forever, with no error anywhere and a
 * chat list that simply never fills in.
 *
 * It exists because the splash screen used to do this waiting instead, which
 * meant the app opened as slowly as a sleeping free-tier server woke up.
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

// Re-required per test: the gate is module state and opens exactly once, so a
// suite sharing it would have every test after the first start wide open.
let session: typeof import('../session');

beforeEach(() => {
  jest.resetModules();
  jest.clearAllMocks();
  mockGetItem.mockResolvedValue(null);
  mockSetItem.mockResolvedValue(undefined);
  mockDeleteItem.mockResolvedValue(undefined);
  session = require('../session');
});

/** Resolves to true if `promise` settles within a turn or two. */
async function settled(promise: Promise<unknown>): Promise<boolean> {
  const marker = Symbol('pending');
  const race = await Promise.race([
    promise,
    new Promise((resolve) => setTimeout(() => resolve(marker), 10)),
  ]);
  return race !== marker;
}

describe('the launch gate', () => {
  it('holds a request until the session is known', async () => {
    const pending = session.getAccessToken();

    expect(await settled(pending)).toBe(false);

    session.openSessionGate();
    await expect(pending).resolves.toBeNull();
  });

  it('lets everything through once opened', async () => {
    session.setAccessToken('a-token');
    session.openSessionGate();

    await expect(session.getAccessToken()).resolves.toBe('a-token');
    await expect(session.getAccessToken()).resolves.toBe('a-token');
  });

  it('opens for every waiter, not just the first', async () => {
    const waiters = [session.getAccessToken(), session.getAccessToken()];
    session.openSessionGate();

    await expect(Promise.all(waiters)).resolves.toEqual([null, null]);
  });

  it('can be opened more than once without complaint', () => {
    session.openSessionGate();
    expect(() => session.openSessionGate()).not.toThrow();
  });

  it('lets a caller read the token without waiting', () => {
    // For the callers that cannot await — nothing should hang here even
    // though the gate is shut.
    session.setAccessToken('a-token');
    expect(session.peekAccessToken()).toBe('a-token');
  });
});

describe('a token that aged out while the phone slept', () => {
  beforeEach(() => {
    session.openSessionGate();
    session.setTokenRefresher(null);
  });

  afterEach(() => {
    session.setTokenRefresher(null);
    // `Date.now` is spied on in several of these. Left in place it would
    // leak a fake clock into every test that runs after.
    jest.restoreAllMocks();
  });

  it('renews before handing out a token that has expired', async () => {
    // The journey: recording started, screen locked, twenty minutes passed,
    // the fifteen-minute token died, and no `setTimeout` ran because the
    // device was asleep. The next request is the upload.
    const refresh = jest.fn(async () => {
      session.setAccessToken('a-fresh-token', 900);
      return true;
    });
    session.setTokenRefresher(refresh);
    session.setAccessToken('a-stale-token', 900);

    jest.spyOn(Date, 'now').mockReturnValue(Date.now() + 20 * 60 * 1000);

    await expect(session.getAccessToken()).resolves.toBe('a-fresh-token');
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it('renews inside the margin, before the token actually dies', async () => {
    // A token with twenty seconds left will be dead by the time a slow
    // request arrives, so it is replaced rather than gambled with.
    const refresh = jest.fn(async () => {
      session.setAccessToken('a-fresh-token', 900);
      return true;
    });
    session.setTokenRefresher(refresh);
    session.setAccessToken('nearly-stale', 20);

    await expect(session.getAccessToken()).resolves.toBe('a-fresh-token');
    expect(refresh).toHaveBeenCalled();
  });

  it('does not renew a token that is still good', async () => {
    // The common case, and the one that must stay free: no await, no round
    // trip, on every request the app makes.
    const refresh = jest.fn(async () => true);
    session.setTokenRefresher(refresh);
    session.setAccessToken('a-token', 900);

    await expect(session.getAccessToken()).resolves.toBe('a-token');
    expect(refresh).not.toHaveBeenCalled();
  });

  it('does not renew a token whose expiry nobody stated', async () => {
    // A session restored from a build that did not record one. Treated as
    // "do not second-guess it": refusing to send it would sign somebody out
    // over missing metadata.
    const refresh = jest.fn(async () => true);
    session.setTokenRefresher(refresh);
    session.setAccessToken('a-token');

    await expect(session.getAccessToken()).resolves.toBe('a-token');
    expect(refresh).not.toHaveBeenCalled();
  });

  it('hands back whatever a failed refresh left behind', async () => {
    // A refresh that fails has already cleared the session. The request goes
    // out unauthenticated and earns an honest 401, rather than hanging or
    // throwing somewhere nothing is catching.
    session.setTokenRefresher(async () => {
      session.setAccessToken(null);
      return false;
    });
    session.setAccessToken('a-stale-token', 900);
    jest.spyOn(Date, 'now').mockReturnValue(Date.now() + 20 * 60 * 1000);

    await expect(session.getAccessToken()).resolves.toBeNull();
  });

  it('does nothing surprising when no refresher is registered', async () => {
    // Before `AuthProvider` mounts, and after it unmounts.
    session.setAccessToken('a-stale-token', 900);
    jest.spyOn(Date, 'now').mockReturnValue(Date.now() + 20 * 60 * 1000);

    await expect(session.getAccessToken()).resolves.toBe('a-stale-token');
  });
});

describe('the stored profile', () => {
  it('comes back as the object that was saved', async () => {
    mockGetItem.mockResolvedValue(JSON.stringify({ id: 'u1', display_name: 'Abhilash' }));

    await expect(session.getStoredUser()).resolves.toEqual({
      id: 'u1',
      display_name: 'Abhilash',
    });
  });

  it('treats unreadable contents as absent rather than throwing', async () => {
    // An older build wrote something else here, or the keychain is unhappy.
    // Launch must not crash on it — the refresh that follows replaces it.
    mockGetItem.mockResolvedValue('{not json');

    await expect(session.getStoredUser()).resolves.toBeNull();
  });

  it('is removed, not blanked, when the session is cleared', async () => {
    await session.clearStoredSession();

    expect(mockDeleteItem).toHaveBeenCalledWith('toktok.user');
    expect(session.peekAccessToken()).toBeNull();
  });

  it('survives a keychain that refuses to write', async () => {
    // A failed save costs one slower launch. It must not cost a sign-in.
    mockSetItem.mockRejectedValue(new Error('keystore unavailable'));

    await expect(session.setStoredUser({ id: 'u1' })).resolves.toBeUndefined();
  });
});
