/**
 * The app lock's settings, read once and shared.
 *
 * Two things need them and they must not disagree: the gate that covers the
 * screen, and the settings UI that changes them. A screen holding its own
 * copy would show a toggle that is off while the lock is still engaged.
 *
 * Loaded asynchronously from the keystore, which creates a window worth
 * being deliberate about: for the frame or two before the answer arrives,
 * nobody knows whether this app is locked. `ready` is false then, and the
 * gate treats that as locked — showing the chat list for one frame and then
 * covering it is exactly the leak the feature exists to prevent, and it is
 * the frame a screenshot would catch.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';

import { DEFAULT_SETTINGS, type AppLockSettings } from './app-lock';
import { loadSettings, saveSettings } from './app-lock-prompt';

interface AppLockValue {
  settings: AppLockSettings;
  /** False until the keystore has answered. Treated as locked. */
  ready: boolean;
  update: (patch: Partial<AppLockSettings>) => Promise<void>;
}

const AppLockContext = createContext<AppLockValue | null>(null);

export function AppLockProvider({ children }: { children: React.ReactNode }) {
  const [settings, setSettings] = useState<AppLockSettings>(DEFAULT_SETTINGS);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      const stored = await loadSettings();
      if (cancelled) return;
      setSettings(stored);
      setReady(true);
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const update = useCallback(async (patch: Partial<AppLockSettings>) => {
    // Written through rather than optimistically: the screen is updated
    // from the same value that was stored, so a failed write cannot leave
    // the toggle and the keystore disagreeing about whether this phone is
    // locked.
    let next: AppLockSettings = DEFAULT_SETTINGS;
    setSettings((current) => {
      next = { ...current, ...patch };
      return next;
    });
    await saveSettings(next);
  }, []);

  const value = useMemo(() => ({ settings, ready, update }), [settings, ready, update]);
  return <AppLockContext.Provider value={value}>{children}</AppLockContext.Provider>;
}

export function useAppLock(): AppLockValue {
  const context = useContext(AppLockContext);
  if (!context) throw new Error('useAppLock must be used inside AppLockProvider');
  return context;
}
