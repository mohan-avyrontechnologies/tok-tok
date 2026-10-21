/**
 * The root.
 *
 * Providers wrap the whole tree and the navigator decides, from one piece of
 * state, whether this person is looking at the auth stack or the app. Routing
 * on `status` rather than on a redirect inside each screen is what keeps the
 * sign-in screen from flashing for a frame on a cold start that is about to
 * resolve to a signed-in session.
 */
import { useEffect } from 'react';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { Stack, usePathname, useRouter, useSegments } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import * as SplashScreen from 'expo-splash-screen';
import * as Notifications from 'expo-notifications';
import * as Linking from 'expo-linking';
import { ShareIntentProvider, useShareIntentContext } from 'expo-share-intent';

import * as alarms from '@/lib/alarms';
import * as receipts from '@/lib/notification-receipts';
import { loadPlayback } from '@/lib/playback-store';
// Imported for its side effect, and at module scope deliberately. When
// Android wakes this app to deliver a location fix it creates the process,
// loads the bundle and looks for a task by name — so a task defined only
// inside a screen does not exist yet and the fix is dropped. The symptom is
// a live share that works while the app is open and silently stops the
// moment it is backgrounded.
import '@/lib/location/live-share-task';
// Same reason, same placement: Android loads this bundle to deliver a
// geofence crossing, and a task defined behind a screen does not exist yet
// when it looks. The symptom is a feature that works with the app open and
// never fires when it is closed, which is the only case it is for.
import '@/lib/location/place-fence-task';
import { AlertsProvider } from '@/lib/alerts';
import { AppLockProvider } from '@/lib/app-lock-context';
import { AuthProvider, useAuth } from '@/lib/auth';
import { landingFor } from '@/lib/session';
import * as pendingJoin from '@/lib/pending-join';
import * as push from '@/lib/push';
import { SocketProvider } from '@/lib/socket';
import { useTheme } from '@/lib/theme';

// Held until the session question is answered, so the first frame the user
// sees is the right screen rather than a corrected one.
void SplashScreen.preventAutoHideAsync();

// A reminder that goes off while the app is open should still make a sound.
// The default is to stay silent in the foreground; for an alarm that is the
// wrong default, and it has to be set before the first notification arrives
// rather than inside a component.
alarms.presentEvenWhenOpen();

// What the system actually holds, into the device log. Every notification
// setting on Android is write-only in practice: a channel freezes at
// creation and the frozen copy decides whether the phone makes a noise,
// with nothing anywhere reporting the difference. One line at startup is
// the difference between reading a log and guessing.
void alarms.reportChannels();

// The speech rate and ring duration this phone is set to, into memory.
//
// Before anything can announce, because `announce.speak` is synchronous — it
// is called from a socket handler that races several messages arriving at
// once — and cannot wait on a keychain read. Until this resolves the
// defaults apply, which are a correct answer rather than a placeholder.
void loadPlayback();

function RootNavigator() {
  const { status } = useAuth();
  const segments = useSegments();
  const pathname = usePathname();
  const router = useRouter();
  const theme = useTheme();
  const { hasShareIntent } = useShareIntentContext();

  // Where a tapped notification lands. Registered once, and deliberately
  // outside the auth effect: a notification can arrive at any moment, and a
  // tap that goes nowhere reads as the alarm being broken.
  //
  // The destination comes from the payload rather than from the channel,
  // because the same two kinds arrive by three routes — a local alarm this
  // phone scheduled, a Firebase push from the reminder sweep, and a Firebase
  // push about a message — and only the payload distinguishes them. Anything
  // unrecognised falls back to notes, which is where every notification
  // went before messages could arrive this way.
  // Every notification this phone receives while any JavaScript is running,
  // recorded before anything else happens to it.
  //
  // This is the half of the delivery log the server cannot write: it knows
  // what Firebase accepted, not what arrived. A push that the provider
  // delivered and the phone never saw is the exact shape of three of the
  // failures in this project, and until now nothing anywhere could tell
  // that apart from a push that arrived and made no sound.
  //
  // It cannot cover a notification that arrives with the app closed —
  // nothing runs to see it — and that limit is stated where the row is read
  // rather than papered over with a guess.
  useEffect(() => {
    const received = Notifications.addNotificationReceivedListener((notification) => {
      const data = notification.request.content.data as Record<string, unknown> | null;
      const messageId = typeof data?.message_id === 'string' ? data.message_id : null;
      const channel =
        typeof notification.request.content.data?.channel === 'string'
          ? (notification.request.content.data.channel as string)
          : (notification.request.trigger as { channelId?: string } | null)?.channelId;
      void receipts.arrived(messageId, channel ? `shown on ${channel}` : 'shown');
    });
    return () => received.remove();
  }, []);

  useEffect(() => {
    const subscription = Notifications.addNotificationResponseReceivedListener((response) => {
      // Only a tap on the notification *body* means "take me there". Done and
      // Snooze are answers, not navigation: they are handled by
      // `alarms.respondToActions` and are deliberately configured not to open
      // the app, so routing on them here would undo that and drag somebody
      // into a screen they did not ask for.
      if (response.actionIdentifier !== Notifications.DEFAULT_ACTION_IDENTIFIER) return;

      const data = response.notification.request.content.data as Record<string, unknown> | null;
      const conversationId = data?.conversation_id;
      if (data?.type === 'message' && typeof conversationId === 'string') {
        // `as never`: typed routes cannot narrow a template string.
        router.push(`/thread/${conversationId}` as never);
        return;
      }
      router.push('/(app)/notes');
    });
    return () => subscription.remove();
  }, [router]);

  // Done and Snooze, pressed in the shade. Registered here rather than on the
  // reminders screen for the reason the buttons exist at all: the response
  // arrives whether or not that screen — or the app — is running.
  useEffect(() => alarms.respondToActions(), []);

  // FCM rotates a registration token on its own schedule — a restore from
  // backup, a clear-data, or no reason the app is told. Without this the
  // phone silently stops receiving anything, and there is nothing to notice:
  // everything looks fine and nothing arrives.
  useEffect(() => push.watchForRotation(), []);

  useEffect(() => {
    if (status === 'loading') return;

    void SplashScreen.hideAsync();

    const landing = landingFor(status, segments[0]);
    if (landing) {
      router.replace(landing as never);
      return;
    }

    // A call recording shared in from the phone's dialer. Checked after the
    // two redirects above rather than before them, which is what makes it
    // survive a cold start that has to sign somebody in first: the intent is
    // held by the provider, so when `status` finally turns authenticated this
    // effect runs again and lands on the import screen instead of chats.
    // `pathname` rather than a segment index: typed routes give `segments` a
    // tuple whose length TypeScript already knows, and indexing past it is a
    // compile error rather than the `undefined` the check wants.
    if (status === 'authenticated' && hasShareIntent && pathname !== '/import-call') {
      router.replace('/(app)/import-call');
      return;
    }

    // An invite link tapped by somebody who was not signed in. Same mechanism
    // as the share intent directly above, and for the same reason: the redirect
    // to sign-in would otherwise discard what the app was opened for. The code
    // was stashed by the effect below while `status` was still anonymous, and is
    // taken — not peeked — so this cannot fire twice.
    if (status === 'authenticated' && pendingJoin.isWaiting()) {
      const code = pendingJoin.take();
      if (code) router.replace(`/(app)/join/${code}` as never);
    }
  }, [status, segments, pathname, router, hasShareIntent]);

  // Stash a join code *only* while nobody is signed in.
  //
  // When somebody is already signed in, expo-router resolves `toktok://join/...`
  // to the join route by itself and there is nothing to hold. Remembering it in
  // that case would be actively wrong: the effect above would replace to the
  // same route a second time, and the two would take turns forever.
  const url = Linking.useURL();
  useEffect(() => {
    if (status !== 'anonymous') return;
    const code = pendingJoin.joinCodeFrom(url);
    if (code) pendingJoin.remember(code);
  }, [status, url]);

  return (
    <>
      <StatusBar style={theme.scheme === 'dark' ? 'light' : 'dark'} />
      <Stack
        screenOptions={{
          headerShown: false,
          contentStyle: { backgroundColor: theme.color.ground },
          // Native stack animation, not a JS one — the difference is visible
          // on a mid-range Android the moment the list has any length.
          animation: 'slide_from_right',
        }}
      >
        <Stack.Screen name="(auth)" />
        <Stack.Screen name="(app)" />
      </Stack>
    </>
  );
}

export default function RootLayout() {
  return (
    // Outermost, because the share intent is what the app was launched *for*
    // and the navigator has to read it while deciding the very first screen.
    <ShareIntentProvider
      options={{
        // The file stays put until Import or Discard is tapped. Clearing it on
        // background would throw the recording away for the sake of somebody
        // glancing at a notification, and it is the only copy we were handed.
        resetOnBackground: false,
      }}
    >
      <GestureHandlerRootView style={{ flex: 1 }}>
        <SafeAreaProvider>
          {/* Outside auth, because the lock is a property of this phone
              rather than of whoever is signed in — and it is read from the
              keystore, which has no opinion about sessions. */}
          <AppLockProvider>
            <AuthProvider>
              <SocketProvider>
                {/* Inside the socket, because that is where its news comes
                    from, and inside auth, because it needs to know whose
                    messages are whose. */}
                <AlertsProvider>
                  <RootNavigator />
                </AlertsProvider>
              </SocketProvider>
            </AuthProvider>
          </AppLockProvider>
        </SafeAreaProvider>
      </GestureHandlerRootView>
    </ShareIntentProvider>
  );
}
