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

describe('how many places are being watched', () => {
  /**
   * Asked for because "Background location: allowed" is not the same claim as
   * "places are being watched", and the two come apart in exactly the
   * situation place reminders fail in: a reboot or a force-stop drops
   * Android's geofence list and the permission check stays green throughout.
   */
  const { gradeWatchedPlaces } =
    require('../notification-health') as typeof import('../notification-health');

  it('says the number when there are some', () => {
    expect(gradeWatchedPlaces(3, 'always').detail).toContain('3 places');
    expect(gradeWatchedPlaces(3, 'always').verdict).toBe('ok');
  });

  it('counts one place in the singular', () => {
    expect(gradeWatchedPlaces(1, 'always').detail).toContain('1 place.');
  });

  it('calls zero fine rather than broken', () => {
    // Most people have no place-triggered task. A warning about a feature
    // nobody is using teaches people to ignore this screen.
    expect(gradeWatchedPlaces(0, 'always').verdict).toBe('ok');
    expect(gradeWatchedPlaces(0, 'always').detail).toContain('0 places');
  });

  it('calls zero a fault when it is zero for want of permission', () => {
    /**
     * `syncFences` returns 0 both for "nothing to watch" and for "not allowed
     * to watch", and reporting the second as a cheerful zero is how this
     * screen would come to say everything was fine about the commonest reason
     * a place reminder never arrives.
     */
    const check = gradeWatchedPlaces(0, 'whenInUse');

    expect(check.verdict).toBe('bad');
    expect(check.fix).toContain('Allow all the time');
  });

  it('does not claim a count it could not get', () => {
    // -1 is "could not find out" — offline, or the platform refused the
    // registration. A different answer from watching nothing, and not the
    // same fix.
    const check = gradeWatchedPlaces(-1, 'always');

    expect(check.verdict).toBe('bad');
    expect(check.detail).toContain('Could not find out');
  });
});

describe('when the watched list is rebuilt', () => {
  /**
   * Android drops geofences on reboot and on force-stop — which is what
   * taking an over-the-air update looks like — and there is no event for
   * either. Re-registering is the only repair available, and tying it to one
   * screen means the repair happens only if somebody visits that screen.
   *
   * Source-level, because what is being asserted is *where* the call sits.
   */
  const { readFileSync } = require('node:fs') as typeof import('node:fs');
  const { join } = require('node:path') as typeof import('node:path');
  const root = join(__dirname, '..', '..');

  function source(...parts: string[]): string {
    return readFileSync(join(root, ...parts), 'utf-8');
  }

  it('happens on launch and on every foreground, from the app root', () => {
    const watcher = source('components', 'fence-watcher.tsx');

    expect(watcher).toContain('useEffect');
    expect(watcher).toContain('useAppForeground');
    expect(watcher.match(/syncFences\(\)/g)?.length).toBeGreaterThanOrEqual(2);
    // Mounted for the whole signed-in session rather than by a tab.
    expect(source('app', '(app)', '_layout.tsx')).toContain('FenceWatcher');
  });

  it('happens again when the permission changes', () => {
    // Granting background location later has to register immediately — the
    // foreground path covers a trip to Settings, and this covers the in-app
    // grant.
    expect(source('components', 'location', 'place-consent.tsx')).toContain('void syncFences()');
  });

  it('happens when the health screen is opened', () => {
    // That screen is opened *because* something did not fire, so asking the
    // question is also the repair.
    expect(source('components', 'notification-health.tsx')).toContain('syncFences()');
  });
});
