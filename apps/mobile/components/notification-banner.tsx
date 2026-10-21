/**
 * The line on the chat list that says notifications will not arrive.
 *
 * ## Why a banner and not only a settings screen
 *
 * A health screen answers the question of somebody who already suspects
 * something is wrong. The expensive case is the other one: a phone quietly
 * mis-set for a week, nobody suspecting anything, and the first evidence
 * being a message that never arrived. Every one of those weeks in this
 * project ended with somebody saying "it has been silent for days".
 *
 * So the app says it unprompted, where it cannot be missed, and keeps saying
 * it until it is fixed.
 *
 * ## Only the things that are certainly broken
 *
 * Three states earn a banner: notifications not permitted, no push token
 * registered, and a token the server last accepted too long ago. Each of
 * those means a notification *cannot* arrive, not merely that it might not.
 *
 * Do Not Disturb deliberately does not, even though it is checkable and
 * silences everything — because it is usually somebody's own deliberate
 * choice made twenty seconds ago, and an app that nags about a setting the
 * person just chose teaches them to ignore its banners. It is red on the
 * health screen, which is where somebody looking for an explanation will be.
 *
 * ## And after every update
 *
 * Android resets some of this on an app update, which is exactly when
 * nobody is looking for it. The check re-runs when the bundle id changes, so
 * an update that quietly costs the permission says so on the next launch
 * rather than on the next missed message.
 */
import { useCallback, useEffect, useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import * as Notifications from 'expo-notifications';
import * as Updates from 'expo-updates';
import { useRouter } from 'expo-router';

import { api } from '@/lib/api';
import { useAppForeground } from '@/lib/foreground';
import { gradeToken } from '@/lib/notification-health';
import { useTheme, type as typeScale } from '@/lib/theme';

export function NotificationBanner() {
  const theme = useTheme();
  const router = useRouter();
  const [problem, setProblem] = useState<string | null>(null);

  const check = useCallback(async () => {
    try {
      const permission = await Notifications.getPermissionsAsync();
      if (!permission.granted) {
        setProblem('Notifications are switched off, so nothing will arrive.');
        return;
      }

      const registered = await api.GET('/v1/notifications/devices', {});
      const newest = registered.data?.devices?.[0]?.last_seen_at ?? null;
      const token = gradeToken({
        registeredAt: newest ? new Date(newest).getTime() : null,
        now: Date.now(),
      });
      setProblem(token.verdict === 'bad' ? token.detail : null);
    } catch {
      // Offline. Not a reason to claim notifications are broken — the thing
      // that would deliver one is the thing that is unreachable.
      setProblem(null);
    }
  }, []);

  // On launch, on every return to the app, and once more whenever the bundle
  // changes — which is the moment the OS is most likely to have reset
  // something and the moment nobody is looking.
  useEffect(() => {
    void check();
  }, [check, Updates.updateId]);
  useAppForeground(() => {
    void check();
  });

  if (!problem) return null;

  return (
    <Pressable
      onPress={() => router.push('/(app)/profile')}
      accessibilityRole="button"
      accessibilityLabel={`${problem} Tap to open notification settings.`}
      style={{
        flexDirection: 'row',
        alignItems: 'center',
        gap: theme.space[2],
        marginHorizontal: theme.space[4],
        marginBottom: theme.space[2],
        padding: theme.space[3],
        borderRadius: theme.radius.sm,
        backgroundColor: theme.color.accentWash,
      }}
    >
      <View style={{ flex: 1, gap: 2 }}>
        <Text style={[typeScale.body, { color: theme.color.ink }]}>{problem}</Text>
        <Text style={[typeScale.caption, { color: theme.color.inkMid }]}>
          Tap to check notifications.
        </Text>
      </View>
    </Pressable>
  );
}
