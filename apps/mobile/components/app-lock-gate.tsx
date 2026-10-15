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
  canPromptNow,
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
  // Whether the last attempt came back without an answer, or was refused.
  // Either way the screen has to offer a way forward rather than a spinner —
  // see `promptUnlock` for how a prompt comes to never answer at all.
  const [stalled, setStalled] = useState(false);
  // Bumped to ask again: by returning to the app, and by the Try again
  // button. A counter rather than a boolean so two attempts in a row are two
  // distinct values and the effect actually re-runs.
  const [attempt, setAttempt] = useState(0);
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
    setStalled(false);
    try {
      const outcome = await promptUnlock('Unlock Tok-Tok');
      if (outcome === 'passed') {
        leftAt.current = null;
        setUnlocked(true);
        return;
      }
      // `refused` and `no-answer` both end here, and both need the screen to
      // offer something to tap. They used to be one boolean, which meant the
      // only difference between "they pressed Cancel" and "the prompt never
      // appeared" was that the second one never resolved.
      setStalled(true);
    } finally {
      // Always, so the screen can never be left spinning. The timeout inside
      // `promptUnlock` is what makes that a guarantee rather than a hope.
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
        // And try the prompt again. This is the recovery for the resume race:
        // a prompt requested before the activity was ready never answered,
        // and this is the next moment at which it certainly is.
        setAttempt((n) => n + 1);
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

  // Ask as soon as the lock engages *and the activity can show a prompt*, so
  // the usual path is one glance at a fingerprint reader rather than a tap
  // and then a glance.
  //
  // The `AppState.currentState` check is the fix for the hang. Asking the
  // instant the gate decided it was locked meant asking during the frame the
  // activity was still being handed back from the keyguard, where Android
  // accepts the request and then never shows anything. See `canPromptNow`.
  useEffect(() => {
    if (!canPromptNow({ gate: state, appState: AppState.currentState, asking })) return;
    void unlock();
    // Two dependencies and no more, and that is the whole re-fire policy.
    //
    // `state` fires the first prompt, when the gate decides the app is
    // locked. `attempt` fires every later one, and only two things bump it:
    // returning to the app, and the button. So a refusal re-fires nothing —
    // the person is left looking at Try again, rather than at a prompt
    // raised underneath them in a loop they cannot leave.
    //
    // `unlock` is deliberately absent: its identity changes with `asking`,
    // which would make dismissing a prompt immediately raise another.
    // `stalled` is absent for the same reason, and because reading it here
    // would be reading the value from before `unlock` cleared it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state, attempt]);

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
            {stalled
              ? 'Tok-Tok could not ask your phone to confirm it is you. Tap to try again.'
              : 'Unlock with your fingerprint, face, or your phone’s PIN.'}
          </Text>
          {/* Never a spinner on its own. A spinner is a promise that an
              answer is coming, and the bug this replaces was exactly the
              case where none ever did — so `loading` is only true while a
              prompt is genuinely outstanding, and the label changes to say
              what happened once it is not. */}
          <Button
            label={stalled ? 'Try again' : 'Unlock'}
            onPress={() => {
              setStalled(false);
              setAttempt((n) => n + 1);
            }}
            loading={asking}
          />
        </>
      )}
    </View>
  );
}
