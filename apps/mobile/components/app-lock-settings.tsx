/**
 * Settings → Privacy. Turning the lock on, and choosing how patient it is.
 *
 * ## Both directions are guarded
 *
 * Turning the lock *off* asks for the device unlock, which looks like
 * friction and is the entire point: a lock anybody can switch off by
 * picking up an open phone protects nothing. Turning it *on* asks too,
 * which is less obvious and equally necessary — it proves the thing works
 * on this device before somebody relies on it, rather than discovering at
 * the moment they need it that the fingerprint reader was broken all along.
 *
 * ## A phone with no screen lock
 *
 * The toggle stays off and says why, rather than flipping on and then
 * reverting a moment later, which reads as a bug rather than a condition.
 * Checked when this screen appears rather than once at launch: somebody who
 * goes to add a PIN and comes back should find it works.
 */
import { useCallback, useEffect, useState } from 'react';
import { Alert, Pressable, Switch, Text, View } from 'react-native';

import {
  LOCK_DELAYS,
  NO_DEVICE_LOCK_MESSAGE,
  canLock,
  lockDelayLabel,
  type DeviceAuth,
  type LockDelay,
} from '@/lib/app-lock';
import { useAppLock } from '@/lib/app-lock-context';
import * as push from '@/lib/push';
import { deviceAuth, promptUnlock } from '@/lib/app-lock-prompt';
import { useTheme, type as typeScale } from '@/lib/theme';

export function AppLockSettingsPanel() {
  const theme = useTheme();
  const { settings, update } = useAppLock();
  const [auth, setAuth] = useState<DeviceAuth | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(() => {
    void deviceAuth().then(setAuth);
  }, []);

  useEffect(refresh, [refresh]);

  const available = auth !== null && canLock(auth);

  async function toggle(next: boolean) {
    if (busy) return;
    if (next && !available) {
      // Re-checked first: they may have just gone and set one.
      const now = await deviceAuth();
      setAuth(now);
      if (!canLock(now)) {
        Alert.alert('No screen lock', NO_DEVICE_LOCK_MESSAGE);
        return;
      }
    }

    setBusy(true);
    try {
      // The same challenge in both directions. Turning it off without one
      // would make the lock a formality; turning it on without one would
      // let somebody enable a lock they cannot themselves pass.
      const passed = await promptUnlock(
        next ? 'Confirm it is you to turn on App lock' : 'Confirm it is you to turn off App lock',
      );
      if (!passed) return;
      await update({ enabled: next });
    } finally {
      setBusy(false);
    }
  }

  return (
    <View style={{ gap: theme.space[3] }}>
      <Text style={[typeScale.title, { color: theme.color.ink }]}>Privacy</Text>

      <View style={{ flexDirection: 'row', alignItems: 'center', gap: theme.space[3] }}>
        <Switch
          value={settings.enabled}
          onValueChange={(next) => void toggle(next)}
          disabled={busy}
          trackColor={{ true: theme.color.accent, false: theme.color.rule }}
          accessibilityLabel="App lock"
        />
        <Text style={[typeScale.body, { color: theme.color.ink }]}>App lock</Text>
      </View>

      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
        {available
          ? 'Ask for your fingerprint, face or phone PIN before showing Tok-Tok.'
          : NO_DEVICE_LOCK_MESSAGE}
      </Text>

      <View style={{ gap: theme.space[2], opacity: settings.enabled ? 1 : 0.5 }}>
        <Text style={[typeScale.label, { color: theme.color.inkMid }]}>Lock after</Text>
        {LOCK_DELAYS.map((delay: LockDelay) => {
          const chosen = settings.delay === delay;
          return (
            <Pressable
              key={delay}
              onPress={() => void update({ delay })}
              disabled={!settings.enabled}
              accessibilityRole="radio"
              accessibilityState={{ selected: chosen, disabled: !settings.enabled }}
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

      <View
        style={{
          flexDirection: 'row',
          alignItems: 'center',
          gap: theme.space[3],
          opacity: settings.enabled ? 1 : 0.5,
        }}
      >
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
          disabled={!settings.enabled}
          trackColor={{ true: theme.color.accent, false: theme.color.rule }}
          accessibilityLabel="Hide messages on the lock screen"
        />
        <Text style={[typeScale.body, { color: theme.color.ink, flex: 1 }]}>
          Hide messages on the lock screen
        </Text>
      </View>
      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
        Messages stay off the lock screen entirely — no sender, no text. They
        are waiting in the shade once you unlock. Reminders are unaffected.
      </Text>
    </View>
  );
}
