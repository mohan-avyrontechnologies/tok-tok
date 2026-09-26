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
