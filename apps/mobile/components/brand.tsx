/**
 * The Tok-Tok mark, and the waveform it is built from.
 *
 * Drawn with plain views rather than SVG: it is a row of rounded bars, which
 * `View` renders natively with no extra dependency and no parse step at
 * launch. The shape is the same idea the web app's hero resolves into — sound
 * becoming a message — reduced to something that reads at 28 points.
 */
import { useEffect } from 'react';
import { Text, View } from 'react-native';
import Animated, {
  useAnimatedStyle,
  useSharedValue,
  withDelay,
  withRepeat,
  withSequence,
  withTiming,
  ReduceMotion,
} from 'react-native-reanimated';

import { useTheme, type as typeScale } from '@/lib/theme';

/** Relative bar heights. Uneven on purpose — an even bank reads as a meter. */
const BARS = [0.35, 0.62, 1, 0.78, 0.45, 0.9, 0.55];

export function Waveform({
  height = 28,
  color,
  animated = true,
}: {
  height?: number;
  color?: string;
  animated?: boolean;
}) {
  const theme = useTheme();
  const tint = color ?? theme.color.accent;

  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 3, height }}>
      {BARS.map((scale, index) => (
        <Bar key={index} index={index} scale={scale} height={height} color={tint} animated={animated} />
      ))}
    </View>
  );
}

function Bar({
  index,
  scale,
  height,
  color,
  animated,
}: {
  index: number;
  scale: number;
  height: number;
  color: string;
  animated: boolean;
}) {
  const value = useSharedValue(scale);

  useEffect(() => {
    if (!animated) return;
    // `ReduceMotion.System` is the whole accessibility story here: with
    // "remove animations" on, Reanimated holds the resting value instead of
    // looping, so the mark still reads as a waveform — it just stops moving.
    value.value = withDelay(
      index * 90,
      withRepeat(
        withSequence(
          withTiming(Math.min(1, scale + 0.25), { duration: 520, reduceMotion: ReduceMotion.System }),
          withTiming(Math.max(0.25, scale - 0.2), { duration: 520, reduceMotion: ReduceMotion.System }),
        ),
        -1,
        true,
        undefined,
        ReduceMotion.System,
      ),
    );
  }, [animated, index, scale, value]);

  const style = useAnimatedStyle(() => ({ height: height * value.value }));

  return (
    <Animated.View
      style={[
        { width: 3, borderRadius: 2, backgroundColor: color },
        style,
      ]}
    />
  );
}

/** Wordmark plus waveform, for the auth screens. */
export function Wordmark({ animated = true }: { animated?: boolean }) {
  const theme = useTheme();
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: theme.space[3] }}>
      <View
        style={{
          width: 40,
          height: 40,
          borderRadius: theme.radius.md,
          backgroundColor: theme.color.accent,
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        <Waveform height={18} color="#FFFFFF" animated={animated} />
      </View>
      <Text style={[typeScale.title, { color: theme.color.ink, letterSpacing: -0.4 }]}>
        Tok-Tok
      </Text>
    </View>
  );
}
