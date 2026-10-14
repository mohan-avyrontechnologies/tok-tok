/**
 * Settings → Privacy. How patient the lock is, and what the lock screen shows.
 *
 * ## There is no on switch any more
 *
 * The lock is mandatory. What is left here is the grace period and the
 * notification option, and removing the switch removed more than a control:
 * a setting that could be off could also be silently off, which is what was
 * happening — `app-lock-context.tsx` has the write that kept saving the
 * defaults over whatever somebody chose.
 *
 * It also removed the two confirmations this screen used to ask for. Proving
 * who you are to turn a lock *off* was the point of them; with nothing to
 * turn off, a prompt on the way to changing a grace period is friction that
 * buys nothing — the person is already past the lock to be on this screen at
 * all.
 *
 * ## A phone with no screen lock
 *
 * Says so, and offers the way to fix it. Checked when this screen appears
 * rather than once at launch: somebody who goes to add a PIN and comes back
 * should find it works. The gate shows the same explanation with a way past;
 * here there is nothing to get past, so it is an explanation and a button.
 */
import { useCallback, useEffect, useState } from 'react';
import { Pressable, Switch, Text, View } from 'react-native';

import {
  LOCK_DELAYS,
  NO_DEVICE_LOCK_MESSAGE,
  canLock,
  lockDelayLabel,
  type DeviceAuth,
  type LockDelay,
} from '@/lib/app-lock';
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

      <View style={{ gap: theme.space[2] }}>
        <Text style={[typeScale.label, { color: theme.color.inkMid }]}>Lock after</Text>
        {LOCK_DELAYS.map((delay: LockDelay) => {
          const chosen = settings.delay === delay;
          return (
            <Pressable
              key={delay}
              onPress={() => void update({ delay })}
              accessibilityRole="radio"
              accessibilityState={{ selected: chosen }}
              accessibilityLabel={lockDelayLabel(delay)}
              hitSlop={6}
              style={{ flexDirection: 'row', alignItems: 'center', gap: theme.space[3] }}
            >
              {/* Drawn from Views like every other glyph here — this app has
                  no icon set. */}
              <View
                style={{
                  width: 18,
                  height: 18,
                  borderRadius: 9,
                  borderWidth: 1.5,
                  borderColor: chosen ? theme.color.accent : theme.color.rule,
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
              >
                {chosen && (
                  <View
                    style={{
                      width: 9,
                      height: 9,
                      borderRadius: 5,
                      backgroundColor: theme.color.accent,
                    }}
                  />
                )}
              </View>
              <Text style={[typeScale.body, { color: theme.color.ink }]}>
                {lockDelayLabel(delay)}
              </Text>
            </Pressable>
          );
        })}
      </View>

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
