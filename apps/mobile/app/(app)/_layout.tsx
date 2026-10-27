/**
 * The signed-in shell.
 *
 * Bottom tabs for the places a person lives — their conversations, the
 * things they have agreed to, what was recorded, what they are asking
 * documents about, who owes whom, and themselves. The thread is pushed on
 * top as a stack screen rather than being a tab: a thread is somewhere you
 * go *into* and come back from, and making it a tab would lose the back
 * gesture Android users expect to close it.
 *
 * ## Six, and why it is the ceiling
 *
 * This said five for a long time, and five is the comfortable number. Money
 * made it six: it is one of the two things people most reliably forget and
 * most reliably fall out over, and a ledger you have to go looking for is a
 * ledger nobody reconciles. The alternative was demoting Documents, which
 * works today, to make room — a worse trade than a tighter bar.
 *
 * Six is the ceiling rather than a new baseline. The labels are already as
 * short as they can honestly be ("Recs" would not be), and a seventh tab
 * would have to replace one of these rather than join them.
 *
 * The same names appear in the web rail — see
 * `apps/web/components/nav/sections.ts` — because the thing that has to
 * match across the two is the vocabulary. Search, notifications and
 * settings are deliberately *not* here: a tab is a place you live, those
 * are errands, and on web they sit in the rail's footer for the same
 * reason.
 *
 * Icons size themselves with flex rather than a fixed width. At four tabs a
 * fixed 64 was fine; at five it overflows a 360dp screen, and a tab bar
 * that overflows does not wrap — it clips the last one. That is why six
 * works at all, and it is also why nothing here may go back to a fixed
 * width.
 */
import { Tabs } from 'expo-router';
import { Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Announcer } from '@/components/announcer';
import { AppLockGate } from '@/components/app-lock-gate';
import { ConfirmYourName } from '@/components/confirm-your-name';
import { FenceWatcher } from '@/components/fence-watcher';
import { Waveform } from '@/components/brand';
import { useAppLock } from '@/lib/app-lock-context';
import { useTheme, type as typeScale } from '@/lib/theme';

function TabIcon({
  focused,
  glyph,
  label,
}: {
  focused: boolean;
  glyph: 'chats' | 'notes' | 'recordings' | 'documents' | 'money' | 'profile';
  label: string;
}) {
  const theme = useTheme();
  const tint = focused ? theme.color.accent : theme.color.inkSoft;

  return (
    <View style={{ alignItems: 'center', justifyContent: 'center', gap: 3, flex: 1 }}>
      {glyph === 'chats' ? (
        // The waveform doubles as the chats icon: it is the product's own
        // mark, and it stops the tab bar looking like every other tab bar.
        <Waveform height={18} color={tint} animated={false} />
      ) : glyph === 'notes' ? (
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
      ) : glyph === 'recordings' ? (
        // A record dot inside a ring — the universal shape for capture, and
        // the same mark the web rail draws.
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
          <View style={{ width: 7, height: 7, borderRadius: 3.5, backgroundColor: tint }} />
        </View>
      ) : glyph === 'money' ? (
        // Two stacked bars, wider than tall — a ledger line rather than a
        // currency symbol. A ₹ or $ would be wrong for half the entries in
        // anybody's ledger, and at 18px a glyph has to read as a shape
        // rather than a character.
        <View style={{ width: 18, height: 18, justifyContent: 'center', gap: 3 }}>
          <View style={{ height: 2, borderRadius: 1, backgroundColor: tint }} />
          <View style={{ height: 2, width: 12, borderRadius: 1, backgroundColor: tint }} />
          <View style={{ height: 2, width: 15, borderRadius: 1, backgroundColor: tint }} />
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
      <Text
        numberOfLines={1}
        style={[typeScale.caption, { color: tint, fontWeight: focused ? '600' : '400' }]}
      >
        {label}
      </Text>
    </View>
  );
}

// The tabs themselves, before anything the system reserves underneath them.
const TAB_CONTENT_HEIGHT = 56;

/**
 * The signed-in app, behind the lock when there is one.
 *
 * The gate wraps the navigator rather than living inside it, which is the
 * only placement that works: a lock rendered within the tabs is a lock with
 * the chat list already mounted behind it — one dropped frame from being
 * visible, and already in whatever the recents switcher captured.
 *
 * Only the signed-in group. Sign-in itself has nothing worth locking and
 * locking it would be a loop: no account, no lock, no way past the lock.
 */
export default function AppLayout() {
  const { settings, ready, auth, recheck, skippedThisLaunch, skipThisLaunch } = useAppLock();

  return (
    <AppLockGate
      settings={settings}
      ready={ready}
      auth={auth}
      recheck={recheck}
      skippedThisLaunch={skippedThisLaunch}
      skipThisLaunch={skipThisLaunch}
    >
      {/* Renders nothing. Mounted here, inside the gate, so a locked phone
          does not read somebody's messages out to the room — and once for
          the whole app, because an announcement is for the person and not
          for whichever screen happens to be on top. */}
      <Announcer />
      {/* Also renders nothing. Here rather than on the Notes tab, which is
          where it was: Android drops registered geofences on reboot and on
          force-stop — the second being exactly what somebody does to take an
          update — and re-registering is the only repair. Tied to one tab, that
          repair only happened if the person happened to open that tab. */}
      <FenceWatcher />
      {/* Renders nothing for anybody whose name was typed rather than
          guessed, which is everybody who signed up after the split. For the
          accounts the migration cut at a space, it asks once — at launch,
          because a wrong split does its damage before anybody goes looking
          for it in Settings. See the component. */}
      <ConfirmYourName />
      <AppTabs />
    </AppLockGate>
  );
}

function AppTabs() {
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
        name="notes"
        options={{
          tabBarIcon: ({ focused }) => <TabIcon focused={focused} glyph="notes" label="Notes" />,
        }}
      />
      <Tabs.Screen
        name="recordings"
        options={{
          tabBarIcon: ({ focused }) => (
            <TabIcon focused={focused} glyph="recordings" label="Recordings" />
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
        name="ledger"
        options={{
          tabBarIcon: ({ focused }) => <TabIcon focused={focused} glyph="money" label="Money" />,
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
      {/* Everything below is reached from somewhere else, not the tab bar.
          `href: null` is what keeps it out: `Tabs` gives every route in this
          directory a button unless told otherwise, and an undeclared route
          becomes a seventh or eighth slot with no icon — which both looks
          broken and squeezes the six that belong there.

          Six, not the five this comment used to say. Money went in as a tab
          rather than a screen inside Notes because it is one of the two
          things people most reliably forget and most reliably fall out over,
          and a feature you have to go looking for is a feature nobody
          reconciles. Six is tighter than five and it is the ceiling: the
          labels are already as short as they can honestly be, and a seventh
          would have to replace something. */}
      <Tabs.Screen name="thread/[id]" options={{ href: null }} />
      {/* Opened by the thread header, for a group. */}
      <Tabs.Screen name="group/[id]" options={{ href: null }} />
      {/* Opened by a `toktok://join/<code>` link. */}
      <Tabs.Screen name="join/[code]" options={{ href: null }} />
      {/* Opened by the share intent in the root navigator. This was missing:
          `import-call` arrived after the list above was written and nothing
          hid it. */}
      <Tabs.Screen name="import-call" options={{ href: null }} />
    </Tabs>
  );
}
