/**
 * What arrives while you are looking at something else.
 *
 * A message reaching the phone has two possible audiences: someone with the
 * app closed, who needs a push notification, and someone already inside it
 * but on another screen, who does not — a system notification for a message
 * you can see arriving is noise. This is for the second case, which is the
 * one the socket already tells us about.
 *
 * It is deliberately not a notification. No permission, no channel, no sound:
 * a banner that slides in, waits, and leaves. Tapping it goes to the thread,
 * which is the only thing anybody wants from it.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import Animated, {
  ReduceMotion,
  useAnimatedStyle,
  useSharedValue,
  withTiming,
} from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useTheme, type as typeScale } from '@/lib/theme';

/** Long enough to read a line, short enough not to sit in the way. */
const DWELL_MS = 4200;

export interface BannerMessage {
  id: string;
  title: string;
  body: string;
  /** Where tapping it should go. Absent for anything not worth opening. */
  href?: string;
  tone?: 'message' | 'reminder';
}

export function Banner({
  message,
  onDismiss,
  onPress,
}: {
  message: BannerMessage | null;
  onDismiss: () => void;
  onPress: (message: BannerMessage) => void;
}) {
  const theme = useTheme();
  const insets = useSafeAreaInsets();
  const offset = useSharedValue(-140);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Held separately from the prop so the banner can animate *out* with its
  // text still on it. Clearing the prop alone would blank the words and then
  // slide an empty card away.
  const [shown, setShown] = useState<BannerMessage | null>(null);

  const hide = useCallback(() => {
    offset.value = withTiming(-140, { duration: 220, reduceMotion: ReduceMotion.System });
    onDismiss();
  }, [offset, onDismiss]);

  useEffect(() => {
    if (!message) return;
    setShown(message);
    offset.value = withTiming(0, { duration: 260, reduceMotion: ReduceMotion.System });

    // Restarted on every new message, so a burst of three does not leave the
    // third on screen for a fraction of a second.
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(hide, DWELL_MS);
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [message, offset, hide]);

  const style = useAnimatedStyle(() => ({ transform: [{ translateY: offset.value }] }));

  if (!shown) return null;

  const reminder = shown.tone === 'reminder';

  return (
    <Animated.View
      pointerEvents="box-none"
      style={[
        {
          position: 'absolute',
          top: insets.top + 6,
          left: 12,
          right: 12,
          // Above the tab bar and any open sheet: this is the one thing on
          // screen that arrived from outside.
          zIndex: 1000,
        },
        style,
      ]}
    >
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${shown.title}. ${shown.body}`}
        onPress={() => {
          hide();
          onPress(shown);
        }}
        style={{
          flexDirection: 'row',
          alignItems: 'center',
          gap: theme.space[3],
          borderRadius: theme.radius.lg,
          borderWidth: 1,
          borderColor: reminder ? theme.color.accent : theme.color.rule,
          backgroundColor: reminder ? theme.color.accentWash : theme.color.surface,
          paddingVertical: theme.space[3],
          paddingHorizontal: theme.space[4],
          // Lifted off the screen rather than drawn on it, so it reads as
          // something that arrived rather than part of the page.
          shadowColor: '#0D1B1E',
          shadowOpacity: 0.16,
          shadowRadius: 16,
          shadowOffset: { width: 0, height: 6 },
          elevation: 8,
        }}
      >
        <View
          style={{
            width: 34,
            height: 34,
            borderRadius: 17,
            alignItems: 'center',
            justifyContent: 'center',
            backgroundColor: reminder ? theme.color.accent : theme.color.accentWash,
          }}
        >
          <Text style={{ fontSize: 16 }}>{reminder ? '⏰' : '💬'}</Text>
        </View>

        <View style={{ flex: 1 }}>
          <Text numberOfLines={1} style={[typeScale.label, { color: theme.color.ink }]}>
            {shown.title}
          </Text>
          <Text numberOfLines={2} style={[typeScale.caption, { color: theme.color.inkMid }]}>
            {shown.body}
          </Text>
        </View>
      </Pressable>
    </Animated.View>
  );
}
