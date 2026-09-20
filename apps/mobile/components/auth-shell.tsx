/**
 * The frame both auth screens sit in.
 *
 * Keyboard handling is the substance here, not decoration. An Android keyboard
 * covers roughly half the screen, and a sign-up form is taller than what is
 * left — so the content scrolls, `keyboardShouldPersistTaps` lets a button be
 * tapped while the keyboard is still up (otherwise the first tap only
 * dismisses it and people think the button is broken), and the padding
 * behaviour keeps the focused field above the keyboard rather than under it.
 */
import type { ReactNode } from 'react';
import {
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  Text,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import Animated, { FadeInDown } from 'react-native-reanimated';

import { Wordmark } from '@/components/brand';
import { useTheme, type as typeScale } from '@/lib/theme';

export function AuthShell({
  title,
  subtitle,
  children,
  footer,
}: {
  title: string;
  subtitle: string;
  children: ReactNode;
  footer?: ReactNode;
}) {
  const theme = useTheme();
  const insets = useSafeAreaInsets();

  return (
    <KeyboardAvoidingView
      style={{ flex: 1, backgroundColor: theme.color.ground }}
      // Android resizes the window itself when `adjustResize` is set, so
      // "height" cooperates with it instead of fighting it. "padding" is the
      // iOS behaviour, kept here for when that target arrives.
      behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
    >
      <ScrollView
        contentContainerStyle={{
          flexGrow: 1,
          paddingTop: insets.top + theme.space[8],
          paddingBottom: insets.bottom + theme.space[6],
          paddingHorizontal: theme.space[6],
          gap: theme.space[8],
        }}
        keyboardShouldPersistTaps="handled"
        showsVerticalScrollIndicator={false}
      >
        <Animated.View entering={FadeInDown.duration(420)}>
          <Wordmark />
        </Animated.View>

        <Animated.View entering={FadeInDown.delay(80).duration(420)} style={{ gap: theme.space[2] }}>
          <Text style={[typeScale.display, { color: theme.color.ink, letterSpacing: -0.6 }]}>
            {title}
          </Text>
          <Text style={[typeScale.body, { color: theme.color.inkSoft }]}>{subtitle}</Text>
        </Animated.View>

        <Animated.View
          entering={FadeInDown.delay(150).duration(420)}
          style={{ gap: theme.space[5] }}
        >
          {children}
        </Animated.View>

        <View style={{ flex: 1 }} />

        {footer ? (
          <Animated.View entering={FadeInDown.delay(220).duration(420)}>{footer}</Animated.View>
        ) : null}
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
