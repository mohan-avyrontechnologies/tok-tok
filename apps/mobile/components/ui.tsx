/**
 * The small set of primitives every screen is built from.
 *
 * Deliberately few. A mobile app this size does not need a component library;
 * it needs a button that always has the right hit area, a field that never
 * hides behind the keyboard, and one avatar that looks the same everywhere.
 */
import { forwardRef, useEffect, useState, type ReactNode } from 'react';
import {
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
  type TextInputProps,
  type ViewStyle,
} from 'react-native';
import Animated, {
  useAnimatedStyle,
  useSharedValue,
  withRepeat,
  withSpring,
  withTiming,
} from 'react-native-reanimated';

import { initial } from '@/lib/chat';
import { type Theme, type Palette, useTheme, type as typeScale } from '@/lib/theme';

const AnimatedPressable = Animated.createAnimatedComponent(Pressable);

/**
 * Android's guidance is 48dp; anything less is a control people miss while
 * walking. Applied here once so no call site has to remember it.
 */
export const MIN_TOUCH = 48;

// ---------------------------------------------------------------------------
// Button
// ---------------------------------------------------------------------------
export function Button({
  label,
  onPress,
  variant = 'primary',
  loading = false,
  disabled = false,
  style,
}: {
  label: string;
  onPress: () => void;
  variant?: 'primary' | 'ghost' | 'danger';
  loading?: boolean;
  disabled?: boolean;
  style?: ViewStyle;
}) {
  const theme = useTheme();
  const pressed = useSharedValue(0);

  // Scale rather than opacity: a button that dims reads as disabled, a button
  // that gives under the finger reads as pressed.
  const animated = useAnimatedStyle(() => ({
    transform: [{ scale: withSpring(1 - pressed.value * 0.03, theme.motion.spring.bubble) }],
  }));

  const inert = disabled || loading;
  const background =
    variant === 'primary' ? theme.color.accent : variant === 'danger' ? theme.color.danger : 'transparent';
  const foreground =
    variant === 'ghost' ? theme.color.inkMid : theme.scheme === 'dark' ? theme.color.ground : '#FFFFFF';

  return (
    <AnimatedPressable
      accessibilityRole="button"
      accessibilityState={{ disabled: inert, busy: loading }}
      disabled={inert}
      onPressIn={() => (pressed.value = 1)}
      onPressOut={() => (pressed.value = 0)}
      onPress={onPress}
      style={[
        {
          minHeight: MIN_TOUCH,
          borderRadius: theme.radius.md,
          backgroundColor: background,
          paddingHorizontal: theme.space[5],
          alignItems: 'center',
          justifyContent: 'center',
          flexDirection: 'row',
          gap: theme.space[2],
          opacity: inert ? 0.55 : 1,
          borderWidth: variant === 'ghost' ? 1 : 0,
          borderColor: theme.color.rule,
        },
        animated,
        style,
      ]}
    >
      {loading && <ActivityIndicator size="small" color={foreground} />}
      <Text style={[typeScale.bodyMedium, { color: foreground }]}>{label}</Text>
    </AnimatedPressable>
  );
}

// ---------------------------------------------------------------------------
// Field
// ---------------------------------------------------------------------------
interface FieldProps extends TextInputProps {
  label: string;
  error?: string | null;
  hint?: string;
}

/**
 * An eye, open or struck through, drawn rather than imported.
 *
 * There is no icon library in this app and no SVG renderer — the tab bar
 * builds its clock and its record dot out of `View`s for the same reason —
 * so this is a rounded rectangle for the lid, a dot for the pupil, and a
 * rotated line when the password is hidden.
 */
function EyeGlyph({ revealed, color }: { revealed: boolean; color: string }) {
  return (
    <View style={{ width: 20, height: 20, alignItems: 'center', justifyContent: 'center' }}>
      <View
        style={{
          width: 19,
          height: 12,
          borderRadius: 7,
          borderWidth: 1.4,
          borderColor: color,
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        <View style={{ width: 5, height: 5, borderRadius: 2.5, backgroundColor: color }} />
      </View>
      {!revealed && (
        <View
          style={{
            position: 'absolute',
            width: 22,
            height: 1.4,
            backgroundColor: color,
            transform: [{ rotate: '-45deg' }],
          }}
        />
      )}
    </View>
  );
}

export const Field = forwardRef<TextInput, FieldProps>(function Field(
  { label, error, hint, style, secureTextEntry, ...rest },
  ref,
) {
  const theme = useTheme();
  // Per field. Two password fields on one screen — a new one and its
  // confirmation — are separate secrets and reveal separately.
  const [revealed, setRevealed] = useState(false);

  // Only a field that *starts* secure gets the control. Reading the prop
  // rather than a separate flag means every existing password field gains
  // the toggle without being touched, and nothing else does.
  const isPassword = secureTextEntry === true;
  const hidden = isPassword && !revealed;

  return (
    <View style={{ gap: theme.space[2] }}>
      <Text style={[typeScale.label, { color: theme.color.inkMid }]}>{label}</Text>
      <View style={{ justifyContent: 'center' }}>
      <TextInput
        ref={ref}
        secureTextEntry={hidden}
        placeholderTextColor={theme.color.inkSoft}
        // Explicit rather than inherited: Android defaults the cursor to the
        // system accent, which is not ours and clashes on the dark ground.
        cursorColor={theme.color.accent}
        selectionColor={theme.color.accent}
        style={[
          typeScale.body,
          {
            minHeight: MIN_TOUCH,
            borderRadius: theme.radius.md,
            borderWidth: 1,
            borderColor: error ? theme.color.danger : theme.color.rule,
            backgroundColor: theme.color.surface,
            color: theme.color.ink,
            paddingHorizontal: theme.space[4],
            // Room for the eye, so a long password does not run under it.
            paddingRight: isPassword ? MIN_TOUCH : theme.space[4],
            paddingVertical: theme.space[3],
          },
          style,
        ]}
        {...rest}
      />
      {isPassword && (
        <Pressable
          onPress={() => setRevealed((value) => !value)}
          accessibilityRole="button"
          accessibilityState={{ selected: revealed }}
          accessibilityLabel={revealed ? 'Hide password' : 'Show password'}
          hitSlop={8}
          style={{
            position: 'absolute',
            right: 0,
            width: MIN_TOUCH,
            height: '100%',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          <EyeGlyph revealed={revealed} color={theme.color.inkSoft} />
        </Pressable>
      )}
      </View>
      {error ? (
        <Text style={[typeScale.caption, { color: theme.color.danger }]}>{error}</Text>
      ) : hint ? (
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>{hint}</Text>
      ) : null}
    </View>
  );
});

// ---------------------------------------------------------------------------
// Avatar
// ---------------------------------------------------------------------------
export function Avatar({
  name,
  size = 44,
  online,
}: {
  name: string;
  size?: number;
  online?: boolean;
}) {
  const theme = useTheme();
  const dot = Math.max(10, size * 0.26);

  return (
    <View style={{ width: size, height: size }}>
      <View
        style={{
          width: size,
          height: size,
          borderRadius: size / 2,
          backgroundColor: theme.color.accentWash,
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        <Text
          style={{
            fontSize: size * 0.4,
            fontWeight: '600',
            color: theme.color.accentInk,
          }}
        >
          {initial(name)}
        </Text>
      </View>
      {online && (
        <View
          style={{
            position: 'absolute',
            right: -1,
            bottom: -1,
            width: dot,
            height: dot,
            borderRadius: dot / 2,
            backgroundColor: theme.color.presence,
            // Ringed in the ground colour so the dot reads as separate from
            // the avatar rather than a smudge on its edge.
            borderWidth: 2,
            borderColor: theme.color.ground,
          }}
        />
      )}
    </View>
  );
}

// ---------------------------------------------------------------------------
// Skeletons
// ---------------------------------------------------------------------------
/**
 * A resting shape, pulsing.
 *
 * Used instead of a spinner wherever the eventual content has a known shape.
 * A spinner says "wait"; a skeleton says "a list is coming, and it is about
 * this long", which makes the same delay feel shorter.
 */
export function Skeleton({
  width,
  height,
  radius,
  style,
}: {
  width: number | `${number}%`;
  height: number;
  radius?: number;
  style?: ViewStyle;
}) {
  const theme = useTheme();
  const pulse = useSharedValue(0.5);

  // In an effect, not during render. Reanimated's strict mode flags a write
  // to a shared value while React is rendering, because render must stay
  // pure — it can run twice, or be thrown away, and the animation would be
  // started twice or against a fiber that never commits.
  //
  // It also fixes the animation itself: assigning during render started a
  // single 0.5 -> 1 fade that then sat still. A skeleton is meant to pulse
  // while the thing it stands in for is loading, which is what `withRepeat`
  // reversing forever actually does.
  useEffect(() => {
    pulse.value = withRepeat(withTiming(1, { duration: 900 }), -1, true);
  }, [pulse]);

  const animated = useAnimatedStyle(() => ({ opacity: pulse.value }));

  return (
    <Animated.View
      style={[
        {
          width,
          height,
          borderRadius: radius ?? theme.radius.sm,
          backgroundColor: theme.color.ruleSoft,
        },
        animated,
        style,
      ]}
    />
  );
}

// ---------------------------------------------------------------------------
// Empty state
// ---------------------------------------------------------------------------
export function EmptyState({
  title,
  detail,
  children,
}: {
  title: string;
  detail: string;
  children?: ReactNode;
}) {
  const theme = useTheme();
  return (
    <View
      style={{
        flex: 1,
        alignItems: 'center',
        justifyContent: 'center',
        padding: theme.space[8],
        gap: theme.space[3],
      }}
    >
      <Text style={[typeScale.heading, { color: theme.color.ink, textAlign: 'center' }]}>
        {title}
      </Text>
      <Text style={[typeScale.body, { color: theme.color.inkSoft, textAlign: 'center' }]}>
        {detail}
      </Text>
      {children}
    </View>
  );
}

// ---------------------------------------------------------------------------
// Connection banner
// ---------------------------------------------------------------------------
/**
 * Realtime state, stated plainly.
 *
 * Shown only when something is wrong: a permanent "connected" badge is noise,
 * but silence while messages are not arriving is worse than a line of text.
 */
export function ConnectionBanner({ state }: { state: 'connecting' | 'connected' | 'offline' }) {
  const theme = useTheme();
  if (state === 'connected') return null;

  const offline = state === 'offline';
  return (
    <Animated.View
      style={{
        backgroundColor: offline ? theme.color.dangerWash : theme.color.accentWash,
        paddingVertical: theme.space[2],
        paddingHorizontal: theme.space[4],
        alignItems: 'center',
      }}
    >
      <Text
        style={[
          typeScale.caption,
          { color: offline ? theme.color.danger : theme.color.accentInk },
        ]}
      >
        {offline ? 'Offline — messages will send when you reconnect' : 'Reconnecting…'}
      </Text>
    </Animated.View>
  );
}

// ---------------------------------------------------------------------------
// Screen scaffolding
// ---------------------------------------------------------------------------
export function Screen({ children, style }: { children: ReactNode; style?: ViewStyle }) {
  const theme = useTheme();
  return (
    <View style={[{ flex: 1, backgroundColor: theme.color.ground }, style]}>{children}</View>
  );
}

export function Divider() {
  const theme = useTheme();
  return <View style={{ height: StyleSheet.hairlineWidth, backgroundColor: theme.color.ruleSoft }} />;
}

export type { Theme, Palette };
