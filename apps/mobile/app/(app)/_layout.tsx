/**
 * The signed-in shell.
 *
 * Bottom tabs for the places a person lives — their conversations, what they
 * asked to be reminded of, the documents they are asking about, and
 * themselves — with the thread pushed on top as a stack screen rather than a
 * tab of its own. A thread is somewhere you go *into* and come back from;
 * making it a tab would lose the back gesture that Android users expect to
 * close it.
 */
import { Tabs } from 'expo-router';
import { Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Waveform } from '@/components/brand';
import { useTheme, type as typeScale } from '@/lib/theme';

function TabIcon({
  focused,
  glyph,
  label,
}: {
  focused: boolean;
  glyph: 'chats' | 'reminders' | 'documents' | 'profile';
  label: string;
}) {
  const theme = useTheme();
  const tint = focused ? theme.color.accent : theme.color.inkSoft;

  return (
    <View style={{ alignItems: 'center', justifyContent: 'center', gap: 3, width: 64 }}>
      {glyph === 'chats' ? (
        // The waveform doubles as the chats icon: it is the product's own
        // mark, and it stops the tab bar looking like every other tab bar.
        <Waveform height={18} color={tint} animated={false} />
      ) : glyph === 'reminders' ? (
        // A clock face, drawn from the same primitives as the profile dot so
        // the three tabs read as one set.
        <View
          style={{
            width: 18,
            height: 18,
            borderRadius: 9,
            borderWidth: 2,
            borderColor: tint,
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          <View style={{ width: 2, height: 6, borderRadius: 1, backgroundColor: tint }} />
        </View>
      ) : glyph === 'documents' ? (
        // A sheet with a line on it. Squarer than the two circles either
        // side, which is the whole job of a tab glyph at 18px.
        <View
          style={{
            width: 15,
            height: 18,
            borderRadius: 2,
            borderWidth: 2,
            borderColor: tint,
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          <View style={{ width: 7, height: 2, backgroundColor: tint }} />
        </View>
      ) : (
        <View
          style={{
            width: 18,
            height: 18,
            borderRadius: 9,
            borderWidth: 2,
            borderColor: tint,
          }}
        />
      )}
      <Text style={[typeScale.caption, { color: tint, fontWeight: focused ? '600' : '400' }]}>
        {label}
      </Text>
    </View>
  );
}

// The tabs themselves, before anything the system reserves underneath them.
const TAB_CONTENT_HEIGHT = 56;

export default function AppLayout() {
  const theme = useTheme();
  const insets = useSafeAreaInsets();

  return (
    <Tabs
      screenOptions={{
        headerShown: false,
        tabBarShowLabel: false,
        sceneStyle: { backgroundColor: theme.color.ground },
        tabBarStyle: {
          backgroundColor: theme.color.surface,
          borderTopColor: theme.color.ruleSoft,
          // Measured, not assumed. This was a fixed 64 on Android with a
          // comment saying the platform handled the rest — it does not.
          // Android 15 draws every app edge to edge, so the navigation bar
          // sits *over* the app rather than beside it, and the three system
          // buttons landed directly on top of the tab labels.
          //
          // The inset is whatever that device reserves: tall for three
          // buttons, short for a gesture pill, zero where the bar is hidden.
          // Adding it to both the height and the bottom padding lifts the
          // icons clear while the bar's own background still reaches the
          // bottom of the screen, so nothing shows through beneath it.
          height: TAB_CONTENT_HEIGHT + insets.bottom,
          paddingTop: 8,
          paddingBottom: insets.bottom,
        },
      }}
    >
      <Tabs.Screen
        name="chats"
        options={{
          tabBarIcon: ({ focused }) => <TabIcon focused={focused} glyph="chats" label="Chats" />,
        }}
      />
      <Tabs.Screen
        name="reminders"
        options={{
          tabBarIcon: ({ focused }) => (
            <TabIcon focused={focused} glyph="reminders" label="Reminders" />
          ),
        }}
      />
      <Tabs.Screen
        name="documents"
        options={{
          tabBarIcon: ({ focused }) => (
            <TabIcon focused={focused} glyph="documents" label="Docs" />
          ),
        }}
      />
      <Tabs.Screen
        name="profile"
        options={{
          tabBarIcon: ({ focused }) => (
            <TabIcon focused={focused} glyph="profile" label="You" />
          ),
        }}
      />
      {/* The thread is reached from the list, not the tab bar. */}
      <Tabs.Screen name="thread/[id]" options={{ href: null }} />
    </Tabs>
  );
}
