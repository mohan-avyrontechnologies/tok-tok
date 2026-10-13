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
 * while the lock is merely *enabled*, not while it is *engaged*. A
 * fifteen-minute grace period protects nothing if the chat list is legible
 * in the switcher for those fifteen minutes.
 *
 * The moment of leaving is written down. Nothing counts down: a timer does
 * not survive the process being killed, and Android kills backgrounded apps
 * constantly — precisely when a lock matters.
 *
 * And the lock engages on the way out when the delay is "immediately",
 * rather than waiting to notice on the way back. The difference shows in
 * the switcher preview and in the frame between resuming and the prompt
 * appearing.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState, Text, View, type AppStateStatus } from 'react-native';
import * as ScreenCapture from 'expo-screen-capture';

import { Button } from '@/components/ui';
import { shouldLock, type AppLockSettings } from '@/lib/app-lock';
import { promptUnlock } from '@/lib/app-lock-prompt';
import { useTheme, type as typeScale } from '@/lib/theme';

export function AppLockGate({
  settings,
  ready,
  children,
}: {
  settings: AppLockSettings;
  /** False while the keystore is still answering. Treated as locked. */
  ready: boolean;
  children: React.ReactNode;
}) {
  const theme = useTheme();
  // Starts locked whenever the feature is on. A cold start has no recorded
  // moment of leaving, and `shouldLock` reads that as locked — so this
  // matches it rather than opening for one frame and then closing.
  const [locked, setLocked] = useState(settings.enabled);
  const [asking, setAsking] = useState(false);
  const leftAt = useRef<number | null>(null);

  // Enabled, not engaged. See the note above about when the snapshot is
  // taken.
  useEffect(() => {
    if (settings.enabled) {
      void ScreenCapture.preventScreenCaptureAsync().catch(() => {});
      return () => {
        void ScreenCapture.allowScreenCaptureAsync().catch(() => {});
      };
    }
    void ScreenCapture.allowScreenCaptureAsync().catch(() => {});
    return undefined;
  }, [settings.enabled]);

  // Turning the feature off should not leave somebody staring at a lock
  // screen they can no longer dismiss.
  useEffect(() => {
    if (!settings.enabled) setLocked(false);
  }, [settings.enabled]);

  const unlock = useCallback(async () => {
    if (asking) return;
    setAsking(true);
    try {
      if (await promptUnlock('Unlock Tok-Tok')) {
        leftAt.current = null;
        setLocked(false);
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
        if (shouldLock(settings, leftAt.current, Date.now())) setLocked(true);
        return;
      }
      if (next === 'active' && shouldLock(settings, leftAt.current, Date.now())) {
        setLocked(true);
      }
    });
    return () => subscription.remove();
  }, [settings]);

  // Ask as soon as the lock engages, so the usual path is one glance at a
  // fingerprint reader rather than a tap and then a glance.
  useEffect(() => {
    if (ready && locked && !asking) void unlock();
    // `unlock` is deliberately absent: it changes identity with `asking`,
    // and including it would re-fire the prompt the moment one is
    // dismissed, which on Android is a loop the person cannot escape.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [locked, ready]);

  // Covered until the keystore has answered. Showing the chat list for one
  // frame and then covering it is the exact leak this feature exists to
  // prevent, and that frame is what a screenshot catches.
  if (ready && !locked) return <>{children}</>;

  return (
    <View
      style={{
        flex: 1,
        alignItems: 'center',
        justifyContent: 'center',
        gap: theme.space[4],
        backgroundColor: theme.color.ground,
        padding: theme.space[6],
      }}
    >
      <Text style={[typeScale.title, { color: theme.color.ink, textAlign: 'center' }]}>
        Tok-Tok is locked
      </Text>
      <Text style={[typeScale.body, { color: theme.color.inkMid, textAlign: 'center' }]}>
        Unlock with your fingerprint, face, or your phone’s PIN.
      </Text>
      {/* The prompt fires on its own; this is for when somebody dismisses it
          and needs a way back without leaving and returning to the app. */}
      <Button label="Unlock" onPress={() => void unlock()} loading={asking} />
    </View>
  );
}
