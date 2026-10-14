/**
 * Push, when there is no Firebase.
 *
 * Every test here is the same test: the native module is missing or angry,
 * and the app carries on. That is the only property of this module worth
 * pinning, because the failure it guards against is not "push does not work"
 * — it is a blank screen.
 *
 * `watchForRotation` runs in an effect at the root of the tree. A build made
 * without `google-services.json` has no initialised Firebase app, and merely
 * subscribing to token changes reaches far enough into the native module to
 * throw. An exception there unmounts the app behind a splash screen that has
 * already hidden, with nothing on it to explain itself. That happened, on a
 * real phone, which is why these exist.
 */

const mockAddPushTokenListener = jest.fn();
const mockGetDevicePushToken = jest.fn();
const mockSetChannel = jest.fn();
const mockGetPermissions = jest.fn();
const mockRequestPermissions = jest.fn();

jest.mock('expo-notifications', () => ({
  addPushTokenListener: (...args: unknown[]) => mockAddPushTokenListener(...args),
  getDevicePushTokenAsync: () => mockGetDevicePushToken(),
  setNotificationChannelAsync: (...args: unknown[]) => mockSetChannel(...args),
  getPermissionsAsync: () => mockGetPermissions(),
  requestPermissionsAsync: () => mockRequestPermissions(),
  setNotificationHandler: jest.fn(),
  getAllScheduledNotificationsAsync: jest.fn(async () => []),
  cancelScheduledNotificationAsync: jest.fn(),
  cancelAllScheduledNotificationsAsync: jest.fn(),
  scheduleNotificationAsync: jest.fn(),
  AndroidImportance: { MAX: 5, HIGH: 4 },
  AndroidNotificationVisibility: { PUBLIC: 1, PRIVATE: 0 },
  SchedulableTriggerInputTypes: { DATE: 'date' },
}));

const mockPut = jest.fn();
const mockDelete = jest.fn();
jest.mock('../api', () => ({
  api: {
    PUT: (...args: unknown[]) => mockPut(...args),
    DELETE: (...args: unknown[]) => mockDelete(...args),
  },
}));

import { Platform } from 'react-native';

/** What the native module throws when the app was built without Firebase. */
const NO_FIREBASE = new Error('Default FirebaseApp is not initialized in this process.');

// Re-imported per test rather than once at the top. `push.ts` remembers the
// token it last sent in a module-level variable — deliberately, so a refresh
// every fourteen minutes does not re-send an unchanged string — and a suite
// sharing that variable would have each test start wherever the last one
// happened to leave it.
let push: typeof import('../push');

beforeEach(() => {
  jest.resetModules();
  jest.clearAllMocks();
  jest.spyOn(console, 'warn').mockImplementation(() => {});
  mockGetPermissions.mockResolvedValue({ granted: true });
  mockSetChannel.mockResolvedValue(undefined);
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  push = require('../push');
});

describe('watchForRotation', () => {
  it('does not throw when there is no Firebase app', () => {
    // The blank screen. If this ever throws again, the app does not start.
    mockAddPushTokenListener.mockImplementation(() => {
      throw NO_FIREBASE;
    });

    expect(() => push.watchForRotation()).not.toThrow();
  });

  it('still returns a usable unsubscribe when it failed', () => {
    // React calls the cleanup unconditionally. Returning undefined from a
    // failed subscribe would turn the crash into a different crash, later.
    mockAddPushTokenListener.mockImplementation(() => {
      throw NO_FIREBASE;
    });

    const stop = push.watchForRotation();

    expect(typeof stop).toBe('function');
    expect(() => stop()).not.toThrow();
  });

  it('unsubscribes for real when it worked', () => {
    const remove = jest.fn();
    mockAddPushTokenListener.mockReturnValue({ remove });

    push.watchForRotation()();

    expect(remove).toHaveBeenCalled();
  });
});

describe('register', () => {
  it('reports failure rather than throwing when no token can be had', async () => {
    mockGetDevicePushToken.mockRejectedValue(NO_FIREBASE);

    await expect(push.register()).resolves.toBe(false);
    expect(mockPut).not.toHaveBeenCalled();
  });

  it('survives a notification permission that cannot be asked for', async () => {
    // `register` is called without being awaited, so a rejection here would
    // surface as an unhandled rejection during sign-in.
    mockGetPermissions.mockRejectedValue(NO_FIREBASE);

    await expect(push.register()).resolves.toBe(false);
  });

  it('sends the token to the server when there is one', async () => {
    mockGetDevicePushToken.mockResolvedValue({ type: 'android', data: 'fcm-token' });
    mockPut.mockResolvedValue({ data: { id: 'd1' }, error: undefined });

    await expect(push.register()).resolves.toBe(true);
    // The platform is derived, not asserted as a literal: jest-expo runs this
    // suite under whichever platform its preset selects, and pinning one here
    // would make the test a statement about the runner rather than about the
    // request. What matters is that the server is told the right token, under
    // a name its `valid_platform` constraint accepts.
    const platform = Platform.OS === 'ios' ? 'ios' : 'android';
    expect(mockPut).toHaveBeenCalledWith('/v1/notifications/devices', {
      // Both flags travel with the token for the same reason: the server
      // decides which Android channel to address this phone on, and a
      // channel owns both its lock-screen visibility and its sound.
      //
      // `hide_notification_content` is true with nothing stored, because
      // that is the app lock's default now. On a product whose notifications
      // quote work messages by name, the normal-looking default was the
      // wrong one.
      //
      // Both capabilities are false because jest has no native modules, and
      // false is the safe direction for each: the server keeps sending the
      // sounding reminder channel and the clip-sounding announcement
      // channel, so a phone that can neither ring nor speak for itself still
      // makes a noise.
      body: {
        push_token: 'fcm-token',
        platform,
        hide_notification_content: true,
        rings_natively: false,
        speaks_natively: false,
      },
    });
  });

  it('registers again when the privacy preference changes', async () => {
    /**
     * The token is unchanged, so the usual "already sent this process"
     * short-circuit would skip the request — and turning on "hide messages
     * on the lock screen" would do nothing until FCM happened to rotate the
     * token of its own accord, which can be days.
     */
    mockGetDevicePushToken.mockResolvedValue({ type: 'android', data: 'fcm-token' });
    mockPut.mockResolvedValue({ data: { id: 'd1' }, error: undefined });

    await push.register(false);
    expect(mockPut).toHaveBeenCalledTimes(1);

    // Same token, same preference: nothing to say.
    await push.register(false);
    expect(mockPut).toHaveBeenCalledTimes(1);

    // Same token, different preference: the server has to be told.
    await push.register(true);
    expect(mockPut).toHaveBeenCalledTimes(2);
    expect(mockPut).toHaveBeenLastCalledWith('/v1/notifications/devices', {
      body: expect.objectContaining({ hide_notification_content: true }),
    });
  });

  it('does not re-send an unchanged token', async () => {
    // `applySession` runs on every token refresh and every foreground.
    mockGetDevicePushToken.mockResolvedValue({ type: 'android', data: 'fcm-token' });
    mockPut.mockResolvedValue({ data: { id: 'd1' }, error: undefined });

    await push.register();
    await push.register();

    expect(mockPut).toHaveBeenCalledTimes(1);
  });

  it('reports failure when the server rejects it', async () => {
    mockGetDevicePushToken.mockResolvedValue({ type: 'android', data: 'another-token' });
    mockPut.mockResolvedValue({ data: undefined, error: { message: 'no' } });

    await expect(push.register()).resolves.toBe(false);
  });
});

describe('unregister', () => {
  it('does nothing quietly when there was never a token', async () => {
    mockGetDevicePushToken.mockRejectedValue(NO_FIREBASE);

    await expect(push.unregister()).resolves.toBeUndefined();
    expect(mockDelete).not.toHaveBeenCalled();
  });

  it('survives signing out with no network', async () => {
    mockGetDevicePushToken.mockResolvedValue({ type: 'android', data: 'fcm-token' });
    mockDelete.mockRejectedValue(new Error('offline'));

    await expect(push.unregister()).resolves.toBeUndefined();
  });
});
