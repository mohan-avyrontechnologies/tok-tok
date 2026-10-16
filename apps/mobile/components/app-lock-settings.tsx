/**
 * Settings → Privacy. What the lock does, and what the lock screen shows.
 *
 * ## One control, and it is not the lock
 *
 * The lock is mandatory and its timing is fixed: leaving Tok-Tok and coming
 * back asks for the device unlock, every time, the way a payments app does.
 * So this screen states that and offers the one thing left to decide —
 * whether message text appears on the phone's lock screen.
 *
 * It had a "lock after" choice of immediately, one minute or five. That went
 * because the question is the wrong one to ask: somebody with a reason to
 * lock their messages does not want a slider for how long those messages sit
 * unlocked in the background, and the only real need the grace covered was
 * never about elapsed time. The app's own system screens — a permission
 * prompt, a picker, the camera — take the app out of `active` and bring it
 * back, and those are recognised by `expectingSystemUi` rather than waited
 * out. A mechanism, not a preference, and not on this screen.
 *
 * The on switch went earlier, and removing it removed more than a control:
 * a setting that could be off could also be silently off, which is what was
 * happening — `app-lock-context.tsx` had the write that kept saving the
 * defaults over whatever somebody chose. The two confirmations went with it.
 * Proving who you are to turn a lock *off* was their point; with nothing to
 * turn off, a prompt buys nothing, since being on this screen means already
 * having passed the lock.
 *
 * ## A phone with no screen lock
 *
 * Says so, and offers the way to fix it. Checked when this screen appears
 * rather than once at launch: somebody who goes to add a PIN and comes back
 * should find it works. The gate shows the same explanation with a way past;
 * here there is nothing to get past, so it is an explanation and a button.
 */
import { useCallback, useEffect, useState } from 'react';
import { Switch, Text, View } from 'react-native';

import { NO_DEVICE_LOCK_MESSAGE, canLock, type DeviceAuth } from '@/lib/app-lock';
import { useAppLock } from '@/lib/app-lock-context';
import { deviceAuth, openSecuritySettings } from '@/lib/app-lock-prompt';
import * as push from '@/lib/push';
import { Button } from '@/components/ui';
import { useTheme, type as typeScale } from '@/lib/theme';

export function AppLockSettingsPanel() {
  const theme = useTheme();
  const { settings, update } = useAppLock();
  const [auth, setAuth] = useState<DeviceAuth | null>(null);

  const refresh = useCallback(() => {
    void deviceAuth().then(setAuth);
  }, []);

  useEffect(refresh, [refresh]);

  const available = auth !== null && canLock(auth);

  return (
    <View style={{ gap: theme.space[3] }}>
      <Text style={[typeScale.title, { color: theme.color.ink }]}>Privacy</Text>

      <Text style={[typeScale.body, { color: theme.color.ink }]}>
        Tok-Tok asks for your fingerprint, face or phone PIN before showing anything.
      </Text>

      {!available && (
        <View
          style={{
            backgroundColor: theme.color.accentWash,
            borderRadius: theme.radius.sm,
            padding: theme.space[3],
            gap: theme.space[3],
          }}
        >
          <Text style={[typeScale.caption, { color: theme.color.ink }]}>
            {NO_DEVICE_LOCK_MESSAGE}
          </Text>
          <Button label="Open phone settings" onPress={() => void openSecuritySettings()} />
        </View>
      )}

      {/* Stated, not offered. There is nothing to choose here and a row that
          looks like a control when it is not would be worse than a sentence. */}
      <View
        style={{
          flexDirection: 'row',
          alignItems: 'center',
          gap: theme.space[3],
          paddingVertical: theme.space[2],
        }}
      >
        <Text style={[typeScale.body, { color: theme.color.ink, flex: 1 }]}>App lock</Text>
        <Text style={[typeScale.body, { color: theme.color.inkMid }]}>On (required)</Text>
      </View>

      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
        Tok-Tok asks again every time you leave and come back — switching apps, going to the
        home screen, or the screen turning off. Opening the camera or a file picker from
        inside Tok-Tok does not count as leaving.
      </Text>

      <View style={{ flexDirection: 'row', alignItems: 'center', gap: theme.space[3] }}>
        <Switch
          value={settings.hideNotificationContent}
          onValueChange={(next) => {
            void (async () => {
              await update({ hideNotificationContent: next });
              // Tell the server which channel to address this phone on.
              // Registration is the only place that travels, and it
              // otherwise runs on launch and on sign-in — so without this
              // the change would not take effect until the next launch.
              await push.register(next);
            })();
          }}
          trackColor={{ true: theme.color.accent, false: theme.color.rule }}
          accessibilityLabel="Hide messages on the lock screen"
        />
        <Text style={[typeScale.body, { color: theme.color.ink, flex: 1 }]}>
          Hide messages on the lock screen
        </Text>
      </View>
      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
        On by default. Messages stay off the lock screen entirely — no sender, no text. They
        are waiting in the shade once you unlock. Reminders are unaffected.
      </Text>
    </View>
  );
}
