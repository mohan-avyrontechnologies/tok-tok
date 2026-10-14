/**
 * The screen that covers everything until the phone says who this is.
 *
 * Wraps the signed-in app rather than sitting inside it, which is the only
 * placement that works: a lock rendered *within* the navigator is a lock
 * with the chat list already mounted behind it, one dropped frame away from
 * being visible, and already captured by whatever took the last screenshot.
 *
 * ## Three things happen on leaving, not on returning
 *
 * The recents preview is captured as the app goes away, so anything done
 * about it on return is too late. `preventScreenCaptureAsync` sets
 * `FLAG_SECURE` on Android, which blanks that snapshot — and is applied
 * for as long as the phone is *capable* of locking, not only while the lock
 * is engaged. A five-minute grace period protects nothing if the chat list
 * is legible in the switcher for those five minutes.
 *
 * The moment of leaving is written down. Nothing counts down: a timer does
 * not survive the process being killed, and Android kills backgrounded apps
 * constantly — precisely when a lock matters.
 *
 * And the lock engages on the way out when the delay is "immediately",
 * rather than waiting to notice on the way back. The difference shows in
 * the switcher preview and in the frame between resuming and the prompt
 * appearing.
 *
 * ## The lock is mandatory, so this has a third screen
 *
 * There is no longer an off switch, which means this component can no longer
 * assume the phone is able to satisfy it. A phone with no PIN, pattern,
 * password or fingerprint cannot — and locking it anyway would be an app
 * nobody can open. So `gateState` has an `unavailable` answer, and it gets a
 * screen that explains, offers the way to fix it, and offers a way past.
 *
 * The way past is per launch and is never written down. Somebody who adds a
 * screen lock later is locked from then on without having to find a setting,
 * and somebody who declines is asked again next time rather than never.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState, Text, View, type AppStateStatus } from 'react-native';
import * as ScreenCapture from 'expo-screen-capture';

import { Button } from '@/components/ui';
import {
  canLock,
  gateState,
  shouldHideFromRecents,
  shouldLock,
  NO_DEVICE_LOCK_MESSAGE,
  type AppLockSettings,
  type DeviceAuth,
} from '@/lib/app-lock';
import { openSecuritySettings, promptUnlock } from '@/lib/app-lock-prompt';
import { useTheme, type as typeScale } from '@/lib/theme';

export function AppLockGate({
  settings,
  ready,
  auth,
  recheck,
  skippedThisLaunch,
  skipThisLaunch,
  children,
}: {
  settings: AppLockSettings;
  /** False while the keystore is still answering. Treated as covered. */
  ready: boolean;
  auth: DeviceAuth | null;
  recheck: () => void;
  skippedThisLaunch: boolean;
  skipThisLaunch: () => void;
  children: React.ReactNode;
}) {
  const theme = useTheme();
  // Starts *not* unlocked. A cold start has no recorded moment of leaving,
  // and `shouldLock` reads that as locked — so this matches it rather than
  // opening for one frame and then closing.
  const [unlocked, setUnlocked] = useState(false);
  const [asking, setAsking] = useState(false);
  const leftAt = useRef<number | null>(null);

  const capable = auth !== null && canLock(auth);

  // Capable, not engaged. See the note above about when the snapshot is
  // taken. A phone with no screen lock is left alone: blanking its switcher
  // would cost the preview and protect nothing.
  useEffect(() => {
    if (shouldHideFromRecents(capable)) {
      void ScreenCapture.preventScreenCaptureAsync().catch(() => {});
      return () => {
        void ScreenCapture.allowScreenCaptureAsync().catch(() => {});
      };
    }
    void ScreenCapture.allowScreenCaptureAsync().catch(() => {});
    return undefined;
  }, [capable]);

  const unlock = useCallback(async () => {
    if (asking) return;
    setAsking(true);
    try {
      if (await promptUnlock('Unlock Tok-Tok')) {
        leftAt.current = null;
        setUnlocked(true);
      }
    } finally {
      setAsking(false);
    }
  }, [asking]);

  useEffect(() => {
    const subscription = AppState.addEventListener('change', (next: AppStateStatus) => {
      if (next === 'background' || next === 'inactive') {
        leftAt.current = Date.now();
        // With no grace period there is nothing to wait for, and engaging
        // now means the app is already locked behind the switcher preview
        // rather than becoming locked a moment after it is reopened.
        if (shouldLock(settings, leftAt.current, Date.now())) setUnlocked(false);
        return;
      }
      if (next === 'active') {
        // Asked again on every return, because the answer changes while the
        // app is away — this is what makes a trip to the security settings
        // take effect without a restart.
        recheck();
        if (shouldLock(settings, leftAt.current, Date.now())) setUnlocked(false);
      }
    });
    return () => subscription.remove();
  }, [settings, recheck]);

  const state = gateState({
    ready,
    auth,
    settings,
    leftAt: leftAt.current,
    now: Date.now(),
    unlocked,
    skippedThisLaunch,
  });

  // Ask as soon as the lock engages, so the usual path is one glance at a
  // fingerprint reader rather than a tap and then a glance.
  useEffect(() => {
    if (state === 'locked' && !asking) void unlock();
    // `unlock` is deliberately absent: it changes identity with `asking`,
    // and including it would re-fire the prompt the moment one is
    // dismissed, which on Android is a loop the person cannot escape.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state]);

  if (state === 'open') return <>{children}</>;

  const cover = {
    flex: 1,
    alignItems: 'center' as const,
    justifyContent: 'center' as const,
    gap: theme.space[4],
    backgroundColor: theme.color.ground,
    padding: theme.space[6],
  };

  if (state === 'unavailable') {
    return (
      <View style={cover}>
        <Text style={[typeScale.title, { color: theme.color.ink, textAlign: 'center' }]}>
          Add a screen lock
        </Text>
        <Text style={[typeScale.body, { color: theme.color.inkMid, textAlign: 'center' }]}>
          {NO_DEVICE_LOCK_MESSAGE}
        </Text>
        <Button label="Open phone settings" onPress={() => void openSecuritySettings()} />
        {/* Second, and quieter, because it is the answer that leaves the app
            unprotected. Offered at all because the alternative is somebody
            who will not set a PIN being locked out of their own messages
            with nothing they can do about it. Asked again next launch. */}
        <Button
          label="Continue without lock"
          variant="ghost"
          onPress={skipThisLaunch}
        />
        <Text style={[typeScale.caption, { color: theme.color.inkSoft, textAlign: 'center' }]}>
          You will be asked again next time you open Tok-Tok.
        </Text>
      </View>
    );
  }

  // `checking` and `locked` both cover the screen. They differ only in
  // whether there is anything to say yet, and saying nothing for the frame
  // or two that `checking` lasts is better than a flash of text.
  return (
    <View style={cover}>
      <Text style={[typeScale.title, { color: theme.color.ink, textAlign: 'center' }]}>
        Tok-Tok is locked
      </Text>
      {state === 'locked' && (
        <>
          <Text style={[typeScale.body, { color: theme.color.inkMid, textAlign: 'center' }]}>
            Unlock with your fingerprint, face, or your phone’s PIN.
          </Text>
          {/* The prompt fires on its own; this is for when somebody dismisses
              it and needs a way back without leaving and returning. */}
          <Button label="Unlock" onPress={() => void unlock()} loading={asking} />
        </>
      )}
    </View>
  );
}
