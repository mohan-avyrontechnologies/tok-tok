/**
 * Handing the fences to Android, and not handing them over twice.
 *
 * ## Why re-registering matters
 *
 * Android delivers an **enter event the moment a fence is registered** around
 * somewhere the phone already is. Reasonable in itself — the answer to "am I
 * inside this?" is yes — and it means every call to `startGeofencingAsync`
 * produces a fresh arrival for every fence the phone is standing in.
 *
 * Observed on a device, twice, six seconds apart: one per foreground sync.
 * For a task that fires on *arriving* that is not cosmetic, because a
 * crossing starts the chase and resets its patience — so the task would
 * start nagging again every time the app was opened at that place.
 * Chase-until-done would become chase-whenever-you-open-the-app.
 */

const mockStartGeofencing = jest.fn();
const mockStopGeofencing = jest.fn();
const mockIsTaskRegistered = jest.fn();
const mockGetForeground = jest.fn();
const mockGetBackground = jest.fn();
const mockApiGet = jest.fn();

jest.mock('expo-location', () => ({
  startGeofencingAsync: (...args: unknown[]) => mockStartGeofencing(...args),
  stopGeofencingAsync: (...args: unknown[]) => mockStopGeofencing(...args),
  getForegroundPermissionsAsync: () => mockGetForeground(),
  getBackgroundPermissionsAsync: () => mockGetBackground(),
  hasServicesEnabledAsync: async () => true,
  PermissionStatus: { GRANTED: 'granted', DENIED: 'denied', UNDETERMINED: 'undetermined' },
  LocationGeofencingEventType: { Enter: 1, Exit: 2 },
  Accuracy: { Balanced: 3, High: 4 },
  ActivityType: { Other: 1 },
}));

jest.mock('expo-task-manager', () => ({
  isTaskRegisteredAsync: (...args: unknown[]) => mockIsTaskRegistered(...args),
  defineTask: jest.fn(),
}));

jest.mock('../api', () => ({
  api: { GET: (...args: unknown[]) => mockApiGet(...args) },
}));

jest.mock('../background-api', () => ({
  backgroundApi: { POST: jest.fn() },
}));

const HOME = {
  place_id: '01PLACEHOME',
  label: 'Home',
  latitude: 17.4401,
  longitude: 78.3489,
  radius_m: 150,
  arrive: false,
  leave: true,
};

let fences: typeof import('../location/place-fences');

function granted(background = 'granted'): void {
  mockGetForeground.mockResolvedValue({ status: 'granted' });
  mockGetBackground.mockResolvedValue({ status: background });
}

beforeEach(() => {
  jest.resetModules();
  jest.clearAllMocks();
  granted();
  mockIsTaskRegistered.mockResolvedValue(true);
  mockApiGet.mockResolvedValue({ data: { fences: [HOME] }, error: undefined });
  mockStartGeofencing.mockResolvedValue(undefined);
  mockStopGeofencing.mockResolvedValue(undefined);
  fences = require('../location/place-fences');
});

describe('handing the set to the OS', () => {
  it('registers what the server says to watch', async () => {
    await expect(fences.syncFences()).resolves.toBe(1);

    expect(mockStartGeofencing).toHaveBeenCalledWith('toktok.location.place-fences', [
      {
        identifier: '01PLACEHOME',
        latitude: 17.4401,
        longitude: 78.3489,
        radius: 150,
        notifyOnEnter: true,
        notifyOnExit: true,
      },
    ]);
  });

  it('does not register an unchanged set a second time', async () => {
    // The fix. Each extra registration is an extra arrival for a place the
    // phone never left.
    await fences.syncFences();
    await fences.syncFences();
    await fences.syncFences();

    expect(mockStartGeofencing).toHaveBeenCalledTimes(1);
  });

  it('registers again when the set actually changes', async () => {
    await fences.syncFences();

    mockApiGet.mockResolvedValue({
      data: { fences: [HOME, { ...HOME, place_id: '01PLACEOFFICE', label: 'Office' }] },
      error: undefined,
    });
    await expect(fences.syncFences()).resolves.toBe(2);

    expect(mockStartGeofencing).toHaveBeenCalledTimes(2);
  });

  it('registers again when a place moves or is resized', async () => {
    // Same ids, different circle. Comparing ids alone would leave the OS
    // watching the old boundary for ever.
    await fences.syncFences();

    mockApiGet.mockResolvedValue({ data: { fences: [{ ...HOME, radius_m: 300 }] }, error: undefined });
    await fences.syncFences();

    expect(mockStartGeofencing).toHaveBeenCalledTimes(2);
  });

  it('registers again when the OS has dropped the task', async () => {
    // The set being unchanged is not evidence that the OS still holds it:
    // location can be switched off and on again inside one process.
    await fences.syncFences();
    mockIsTaskRegistered.mockResolvedValue(false);

    await fences.syncFences();

    expect(mockStartGeofencing).toHaveBeenCalledTimes(2);
  });

  it('registers again after the set was stopped', async () => {
    await fences.syncFences();
    await fences.stopFences();
    await fences.syncFences();

    expect(mockStartGeofencing).toHaveBeenCalledTimes(2);
  });

  it('tries again after a failed registration', async () => {
    // A failure must not be remembered as success, or the next sync would
    // skip the retry and the phone would watch nothing until it restarted.
    mockStartGeofencing.mockRejectedValueOnce(new Error('no'));
    await expect(fences.syncFences()).resolves.toBe(-1);

    mockStartGeofencing.mockResolvedValue(undefined);
    await expect(fences.syncFences()).resolves.toBe(1);
    expect(mockStartGeofencing).toHaveBeenCalledTimes(2);
  });
});

describe('when it will not watch', () => {
  it('registers nothing on foreground-only permission', async () => {
    // The fault that made this feature unreachable: a fence that only runs
    // while somebody is looking at the app is not a fence.
    granted('denied');

    await expect(fences.syncFences()).resolves.toBe(0);
    expect(mockStartGeofencing).not.toHaveBeenCalled();
    expect(mockApiGet).not.toHaveBeenCalled();
  });

  it('stops watching when no task is waiting anywhere', async () => {
    mockApiGet.mockResolvedValue({ data: { fences: [] }, error: undefined });

    await expect(fences.syncFences()).resolves.toBe(0);
    expect(mockStopGeofencing).toHaveBeenCalled();
  });

  it('leaves the OS alone when the list cannot be read', async () => {
    // Offline. Whatever is registered keeps working — a fence already with
    // the OS does not need this app to be reachable.
    mockApiGet.mockResolvedValue({ data: undefined, error: { message: 'nope' } });

    await expect(fences.syncFences()).resolves.toBe(-1);
    expect(mockStopGeofencing).not.toHaveBeenCalled();
    expect(mockStartGeofencing).not.toHaveBeenCalled();
  });
});

describe('translating what the platform reports', () => {
  it('reads the two edges', () => {
    expect(fences.crossingFor(1)).toBe('arrive');
    expect(fences.crossingFor(2)).toBe('leave');
  });

  it('refuses to guess at anything else', () => {
    // Firing on the wrong edge is a reminder to bring the tiffin delivered
    // on the way out of the house.
    expect(fences.crossingFor(99 as never)).toBeNull();
  });
});
