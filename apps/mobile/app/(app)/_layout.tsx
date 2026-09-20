/**
 * The signed-in shell.
 *
 * Bottom tabs for the two places a person lives — their conversations and
 * themselves — with the thread pushed on top as a stack screen rather than a
 * third tab. A thread is somewhere you go *into* and come back from; making it
 * a tab would lose the back gesture that Android users expect to close it.
 */
import { Tabs } from 'expo-router';
import { Platform, Text, View } from 'react-native';

import { Waveform } from '@/components/brand';
import { useTheme, type as typeScale } from '@/lib/theme';

function TabIcon({
  focused,
  glyph,
  label,
}: {
  focused: boolean;
  glyph: 'chats' | 'reminders' | 'profile';
  label: string;
}) {
  const theme = useTheme();
  const tint = focused ? theme.color.accent : theme.color.inkSoft;

  return (
    <View style={{ alignItems: 'center', justifyContent: 'center', gap: 3, width: 72 }}>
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

export default function AppLayout() {
  const theme = useTheme();

  return (
    <Tabs
      screenOptions={{
        headerShown: false,
        tabBarShowLabel: false,
        sceneStyle: { backgroundColor: theme.color.ground },
        tabBarStyle: {
          backgroundColor: theme.color.surface,
          borderTopColor: theme.color.ruleSoft,
          // Tall enough to clear the gesture bar without the icons sitting on
          // it. Android's own inset handling covers the rest.
          height: Platform.OS === 'android' ? 64 : 84,
          paddingTop: 8,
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
