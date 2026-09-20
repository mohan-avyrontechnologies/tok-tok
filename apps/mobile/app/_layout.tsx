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
import { Stack, useRouter, useSegments } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import * as SplashScreen from 'expo-splash-screen';

import { AuthProvider, useAuth } from '@/lib/auth';
import { SocketProvider } from '@/lib/socket';
import { useTheme } from '@/lib/theme';

// Held until the session question is answered, so the first frame the user
// sees is the right screen rather than a corrected one.
void SplashScreen.preventAutoHideAsync();

function RootNavigator() {
  const { status } = useAuth();
  const segments = useSegments();
  const router = useRouter();
  const theme = useTheme();

  useEffect(() => {
    if (status === 'loading') return;

    void SplashScreen.hideAsync();

    const inAuthGroup = segments[0] === '(auth)';
    if (status === 'anonymous' && !inAuthGroup) {
      router.replace('/(auth)/sign-in');
    } else if (status === 'authenticated' && inAuthGroup) {
      router.replace('/(app)/chats');
    }
  }, [status, segments, router]);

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
    <GestureHandlerRootView style={{ flex: 1 }}>
      <SafeAreaProvider>
        <AuthProvider>
          <SocketProvider>
            <RootNavigator />
          </SocketProvider>
        </AuthProvider>
      </SafeAreaProvider>
    </GestureHandlerRootView>
  );
}
