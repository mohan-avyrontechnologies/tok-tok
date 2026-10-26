/**
 * Settings → Notifications: can a notification actually reach you.
 *
 * ## Why this screen exists
 *
 * Five investigations into "it was silent" began with a USB cable and ended
 * at a single setting or a single piece of state: a permission never
 * requested, a channel Android had muted, a battery manager that had put the
 * app to sleep, a push token the server had pruned, a background permission
 * nothing asked for. In every case the app either knew or could have known,
 * and said nothing.
 *
 * So it says it here, all of it at once, in the state Android actually holds
 * rather than the state the app believes it asked for. The grading lives in
 * `lib/notification-health.ts` where it can be tested; this reads the
 * platform and draws the answers.
 *
 * ## The amber ones are the honest part
 *
 * Battery optimisation and the notification volume cannot be read from
 * JavaScript in this build. They are shown amber with what to check, not
 * green — a green beside a setting that is in fact strangling the app is
 * precisely how three days went into the announcement bug. When a native
 * build is next cut, `expo-intent-launcher` and a `PowerManager` call turn
 * both of them into real checks and these two comments into history.
 */
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Linking, Pressable, ScrollView, Text, View } from 'react-native';
import * as Notifications from 'expo-notifications';

import { Button, Screen } from '@/components/ui';
import { api } from '@/lib/api';
import { CHANNELS } from '@/lib/alarms';
import { currentGrant } from '@/lib/location/capture';
import { syncFences } from '@/lib/location/place-fences';
import {
  describeLastPush,
  gradeBackgroundLocation,
  gradeWatchedPlaces,
  gradeChannel,
  gradeDoNotDisturb,
  gradePermission,
  gradeToken,
  unreadableChecks,
  worstOf,
  type Check,
  type ChannelExpectation,
  type ChannelState,
} from '@/lib/notification-health';
import { load as loadEvents, lastArrival, type NotificationEvent } from '@/lib/notification-events';
import * as push from '@/lib/push';
import { useTheme, type as typeScale } from '@/lib/theme';

/**
 * What each channel was created to be.
 *
 * The importance numbers are the ones `alarms.ts` asks for at creation. They
 * are repeated rather than imported because the comparison is against what
 * Android *holds*, and a check that read both sides from the same constant
 * would pass whatever Android had done to it.
 */
const EXPECTED: ChannelExpectation[] = [
  { id: CHANNELS.message, label: 'Messages', importance: 4, audible: true },
  { id: CHANNELS.privateMessage, label: 'Messages (content hidden)', importance: 4, audible: true },
  { id: CHANNELS.reminder, label: 'Reminders', importance: 5, audible: true },
  { id: CHANNELS.obligation, label: 'Tasks', importance: 3, audible: true },
  // The half-second chime that precedes a spoken announcement. Graded like
  // the rest: a muted chime means an announcement arrives with nothing to
  // mark it, on precisely the phones that asked to be read to.
  { id: CHANNELS.announceChime, label: 'Announcement chime', importance: 4, audible: true },
  // And the silent one, checked for the opposite: it is *supposed* to make no
  // sound, so `audible: false` stops a permanent red appearing beside a
  // channel that is working exactly as designed.
  { id: CHANNELS.announceSilent, label: 'Announcements (app reads them)', importance: 4, audible: false },
];

export function NotificationHealth() {
  const theme = useTheme();
  const [checks, setChecks] = useState<Check[] | null>(null);
  const [events, setEvents] = useState<NotificationEvent[]>([]);
  const [busy, setBusy] = useState(false);

  const run = useCallback(async () => {
    setBusy(true);
    const found: Check[] = [];

    const permission = await Notifications.getPermissionsAsync().catch(() => null);
    found.push(
      gradePermission({
        granted: permission?.granted ?? false,
        importance: permission?.android?.importance,
      }),
    );
    found.push(gradeDoNotDisturb(permission?.android?.interruptionFilter));

    // The channels as Android holds them, which is the only version that
    // decides whether a sound comes out.
    const live = await Notifications.getNotificationChannelsAsync().catch(() => []);
    const byId = new Map<string, ChannelState>(
      (live ?? []).map((channel) => [
        channel.id,
        {
          id: channel.id,
          importance: channel.importance as unknown as number,
          sound: channel.sound,
          bypassDnd: channel.bypassDnd,
        },
      ]),
    );
    for (const expectation of EXPECTED) {
      found.push(gradeChannel(expectation, byId.get(expectation.id)));
    }

    const grant = await currentGrant();
    found.push(gradeBackgroundLocation(grant));

    // Re-registered as it is counted, which is the useful shape here: this
    // screen is opened *because* a place reminder did not fire, and the
    // commonest cause is a geofence list Android dropped on reboot. Asking
    // the question repairs it and reports the repaired number.
    //
    // The grant goes in with the count because `syncFences` returns 0 both
    // for "nothing to watch" and for "not allowed to watch", and those are
    // not the same news.
    found.push(gradeWatchedPlaces(await syncFences().catch(() => -1), grant));

    // The token, as the *server* last accepted it — not as this phone
    // remembers asking. A token the server has pruned is the failure this
    // check exists for, and only the server knows about it. Read rather
    // than re-registered, because re-registering would repair the fault
    // being looked for and report green.
    const registered = await api.GET('/v1/notifications/devices', {}).catch(() => null);
    const newest = registered?.data?.devices?.[0]?.last_seen_at ?? null;
    found.push(
      gradeToken({ registeredAt: newest ? new Date(newest).getTime() : null, now: Date.now() }),
    );

    const log = await loadEvents();
    setEvents(log);
    found.push(describeLastPush({ at: lastArrival(log), now: Date.now() }));
    found.push(...unreadableChecks());

    setChecks(found);
    setBusy(false);
  }, []);

  useEffect(() => {
    void run();
  }, [run]);

  const overall = checks ? worstOf(checks) : 'unknown';

  return (
    <Screen>
      <ScrollView contentContainerStyle={{ padding: theme.space[5], gap: theme.space[4] }}>
        <Text style={[typeScale.title, { color: theme.color.ink }]}>Notifications</Text>
        <Text style={[typeScale.caption, { color: theme.color.inkMid }]}>
          {overall === 'ok'
            ? 'Everything Tok-Tok can check is in order.'
            : overall === 'bad'
              ? 'Something here will stop a notification reaching you.'
              : 'Two things cannot be checked from inside the app — they are marked below.'}
        </Text>

        {checks === null ? (
          <ActivityIndicator color={theme.color.accent} />
        ) : (
          checks.map((check) => <Row key={check.key} check={check} />)
        )}

        <Button
          label={busy ? 'Checking…' : 'Check again'}
          variant="ghost"
          disabled={busy}
          onPress={() => void run()}
        />

        {/* The one-tap fix for a stale or missing token, which is the only
            red item on this screen the app can repair by itself. */}
        <Button
          label="Register for push again"
          variant="ghost"
          disabled={busy}
          onPress={() => {
            setBusy(true);
            void push.register().then(() => run());
          }}
        />

        {/* One tap to the only page this build can open.
            The exact pages — battery optimisation, a single channel's
            settings — need `expo-intent-launcher`, which is native and so
            waits for the next APK. This is one or two taps from all of
            them, and it is honest about being that rather than pretending
            to be a deep link. */}
        <Button label="Open Android settings for Tok-Tok" onPress={() => void Linking.openSettings()} />

        <Text style={[typeScale.label, { color: theme.color.inkMid }]}>
          Last {events.length} notification events
        </Text>
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
          What this phone did, so it can be screenshotted instead of plugged into a laptop.
        </Text>
        {events.length === 0 ? (
          <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
            Nothing recorded yet.
          </Text>
        ) : (
          events.map((event, index) => (
            <View key={`${event.at}:${index}`} style={{ gap: 1 }}>
              <Text style={[typeScale.caption, { color: theme.color.ink }]}>
                {new Date(event.at).toLocaleTimeString()} · {event.what}
              </Text>
              {event.messageId ? (
                <Text
                  style={[typeScale.caption, { color: theme.color.inkSoft, fontSize: 10 }]}
                  numberOfLines={1}
                >
                  {event.messageId}
                </Text>
              ) : null}
            </View>
          ))
        )}
      </ScrollView>
    </Screen>
  );
}

function Row({ check }: { check: Check }) {
  const theme = useTheme();
  const colour =
    check.verdict === 'ok'
      ? theme.color.accent
      : check.verdict === 'bad'
        ? theme.color.danger
        : theme.color.inkMid;

  return (
    <Pressable
      onPress={check.fix ? () => void Linking.openSettings() : undefined}
      accessibilityRole={check.fix ? 'button' : undefined}
      accessibilityLabel={`${check.label}: ${check.detail}`}
      style={{
        flexDirection: 'row',
        gap: theme.space[3],
        padding: theme.space[3],
        borderRadius: theme.radius.sm,
        borderWidth: 1,
        borderColor: theme.color.rule,
      }}
    >
      <View
        style={{
          width: 10,
          height: 10,
          marginTop: 5,
          borderRadius: 5,
          backgroundColor: colour,
        }}
      />
      <View style={{ flex: 1, gap: 2 }}>
        <Text style={[typeScale.body, { color: theme.color.ink }]}>{check.label}</Text>
        <Text style={[typeScale.caption, { color: theme.color.inkMid }]}>{check.detail}</Text>
        {check.fix ? (
          <Text style={[typeScale.caption, { color: colour }]}>{check.fix}</Text>
        ) : null}
      </View>
    </Pressable>
  );
}
