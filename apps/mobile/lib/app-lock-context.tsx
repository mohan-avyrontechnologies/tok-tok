/**
 * The app lock's settings and the device's capability, read once and shared.
 *
 * Two things need them and they must not disagree: the gate that covers the
 * screen, and the settings UI that changes them. A screen holding its own
 * copy would show a delay that is not the one in force.
 *
 * Loaded asynchronously from the keystore, which creates a window worth
 * being deliberate about: for the frame or two before the answer arrives,
 * nobody knows how this app is configured. `ready` is false then, and the
 * gate treats that as covered — showing the chat list for one frame and then
 * covering it is exactly the leak the feature exists to prevent, and it is
 * the frame a screenshot would catch.
 *
 * ## The write that kept losing the setting
 *
 * This file used to compute the next settings *inside* a `setSettings`
 * updater and then persist the variable it had assigned there:
 *
 *     let next = DEFAULT_SETTINGS;
 *     setSettings((current) => { next = { ...current, ...patch }; return next; });
 *     await saveSettings(next);
 *
 * React does not promise to run an updater before the next line. It usually
 * defers it to render, and it runs it twice under StrictMode — so `next` was
 * frequently still `DEFAULT_SETTINGS` when it was written, which wrote the
 * lock *off* a moment after somebody turned it on. It did not always
 * misbehave, because React has an eager-state path that does call the updater
 * immediately when no other update is pending, which is exactly the shape of
 * bug that gets reported as "it resets sometimes".
 *
 * The fix is to not take state out of an updater at all. A ref holds the
 * current value, the next value is computed from it in ordinary code, and
 * that same object is both stored and rendered.
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';

import { DEFAULT_SETTINGS, type AppLockSettings, type DeviceAuth } from './app-lock';
import { deviceAuth, loadSettings, saveSettings } from './app-lock-prompt';

interface AppLockValue {
  settings: AppLockSettings;
  /** False until the keystore has answered. Treated as covered. */
  ready: boolean;
  /**
   * What the phone can authenticate with, or null while that is in flight.
   *
   * Re-read on every foreground rather than once at launch, because the
   * answer changes while the app is away: somebody sent to add a PIN comes
   * back to a phone that can now lock, and should be locked from then on.
   */
  auth: DeviceAuth | null;
  /** Ask the platform again — after a trip to the security settings. */
  recheck: () => void;
  /**
   * Whether this launch has been allowed past without a lock.
   *
   * Never persisted. "Re-checked each launch" is the requirement and the
   * safeguard: declining once must not be a permanent answer, because the
   * phone it was declined on may have a screen lock tomorrow.
   */
  skippedThisLaunch: boolean;
  skipThisLaunch: () => void;
  update: (patch: Partial<AppLockSettings>) => Promise<void>;
}

const AppLockContext = createContext<AppLockValue | null>(null);

export function AppLockProvider({ children }: { children: React.ReactNode }) {
  const [settings, setSettings] = useState<AppLockSettings>(DEFAULT_SETTINGS);
  const [ready, setReady] = useState(false);
  const [auth, setAuth] = useState<DeviceAuth | null>(null);
  const [skippedThisLaunch, setSkipped] = useState(false);

  /**
   * The authority on the current settings, for `update` to build from.
   *
   * A ref rather than the state variable because `update` must not close over
   * a stale render's copy: two changes in quick succession — the delay and
   * then the notification switch — would otherwise have the second overwrite
   * the first with a value read before it happened.
   */
  const current = useRef<AppLockSettings>(DEFAULT_SETTINGS);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      const stored = await loadSettings();
      if (cancelled) return;
      current.current = stored;
      setSettings(stored);
      setReady(true);
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const recheck = useCallback(() => {
    void deviceAuth().then(setAuth);
  }, []);

  useEffect(recheck, [recheck]);

  const skipThisLaunch = useCallback(() => setSkipped(true), []);

  const update = useCallback(async (patch: Partial<AppLockSettings>) => {
    // Computed here, in ordinary code, from the ref. Not inside a state
    // updater — see the note at the top of this file for what that cost.
    const next: AppLockSettings = { ...current.current, ...patch };
    current.current = next;
    setSettings(next);
    await saveSettings(next);
  }, []);

  const value = useMemo(
    () => ({
      settings,
      ready,
      auth,
      recheck,
      skippedThisLaunch,
      skipThisLaunch,
      update,
    }),
    [settings, ready, auth, recheck, skippedThisLaunch, skipThisLaunch, update],
  );
  return <AppLockContext.Provider value={value}>{children}</AppLockContext.Provider>;
}

export function useAppLock(): AppLockValue {
  const context = useContext(AppLockContext);
  if (!context) throw new Error('useAppLock must be used inside AppLockProvider');
  return context;
}
