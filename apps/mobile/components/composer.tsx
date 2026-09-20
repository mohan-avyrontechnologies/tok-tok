/**
 * The mobile composer.
 *
 * Three things this has to get right, in the order people notice them:
 *
 *   1. It must sit above the keyboard, always. The thread's
 *      KeyboardAvoidingView handles the lift; this keeps its own bottom
 *      padding tied to the safe-area inset so it clears the gesture bar when
 *      the keyboard is *down* too.
 *   2. It must grow with the text and then stop. An input that grows without
 *      limit eventually hides the conversation it belongs to.
 *   3. The send and microphone controls swap in place rather than sitting side
 *      by side, because the one you want is always decided by whether there is
 *      text — showing both means one of them is always wrong.
 *
 * The microphone is wired to its own affordance but not to a recorder yet:
 * voice routing already exists as `POST /v1/ai/transcribe` and `/v1/ai/route`,
 * and this app will call those rather than growing a second implementation.
 */
import { useRef, useState } from 'react';
import { Pressable, Text, TextInput, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import Animated, { FadeIn, ZoomIn } from 'react-native-reanimated';

import { Waveform } from '@/components/brand';
import { MIN_TOUCH } from '@/components/ui';
import { useTheme, type as typeScale } from '@/lib/theme';

/** Beyond this the input scrolls instead of growing. */
const MAX_INPUT_HEIGHT = 120;

/** Typing pings are throttled: one per this interval, however fast they type. */
const TYPING_THROTTLE_MS = 2500;

export function Composer({
  onSend,
  onTyping,
  onVoice,
}: {
  onSend: (body: string) => void | Promise<void>;
  onTyping?: () => void;
  onVoice?: () => void;
}) {
  const theme = useTheme();
  const insets = useSafeAreaInsets();
  const [value, setValue] = useState('');
  const [height, setHeight] = useState(0);
  const lastPing = useRef(0);

  const hasText = value.trim().length > 0;

  function change(next: string) {
    setValue(next);
    if (!onTyping) return;
    const now = Date.now();
    // Throttled rather than debounced: the other end should see "typing"
    // while the typing is happening, not once it stops.
    if (now - lastPing.current > TYPING_THROTTLE_MS) {
      lastPing.current = now;
      onTyping();
    }
  }

  function submit() {
    const body = value.trim();
    if (!body) return;
    // Cleared before the await so the next message can be typed immediately;
    // the optimistic bubble is already on screen by then.
    setValue('');
    setHeight(0);
    void onSend(body);
  }

  return (
    <View
      style={{
        flexDirection: 'row',
        alignItems: 'flex-end',
        gap: theme.space[2],
        paddingHorizontal: theme.space[3],
        paddingTop: theme.space[3],
        paddingBottom: insets.bottom + theme.space[3],
        backgroundColor: theme.color.surface,
        borderTopWidth: 1,
        borderTopColor: theme.color.ruleSoft,
      }}
    >
      <View
        style={{
          flex: 1,
          minHeight: MIN_TOUCH,
          maxHeight: MAX_INPUT_HEIGHT,
          borderRadius: theme.radius.xl,
          borderWidth: 1,
          borderColor: theme.color.rule,
          backgroundColor: theme.color.ground,
          justifyContent: 'center',
          paddingHorizontal: theme.space[4],
        }}
      >
        <TextInput
          value={value}
          onChangeText={change}
          placeholder="Message"
          placeholderTextColor={theme.color.inkSoft}
          cursorColor={theme.color.accent}
          selectionColor={theme.color.accent}
          multiline
          onContentSizeChange={(event) => setHeight(event.nativeEvent.contentSize.height)}
          style={[
            typeScale.body,
            {
              color: theme.color.ink,
              paddingTop: theme.space[3],
              paddingBottom: theme.space[3],
              height: Math.min(Math.max(height, 24) + theme.space[6], MAX_INPUT_HEIGHT),
            },
          ]}
        />
      </View>

      {hasText ? (
        <Animated.View entering={ZoomIn.springify().damping(26).stiffness(420)}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Send"
            onPress={submit}
            style={({ pressed }) => ({
              width: MIN_TOUCH,
              height: MIN_TOUCH,
              borderRadius: MIN_TOUCH / 2,
              alignItems: 'center',
              justifyContent: 'center',
              backgroundColor: theme.color.accent,
              transform: [{ scale: pressed ? 0.94 : 1 }],
            })}
          >
            {/* A paper plane as a rotated chevron: no icon font, no SVG
                dependency, and it reads correctly at this size. */}
            <Text style={{ color: '#FFFFFF', fontSize: 20, marginLeft: 2, marginTop: -1 }}>➤</Text>
          </Pressable>
        </Animated.View>
      ) : (
        <Animated.View entering={FadeIn.duration(160)}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Record a voice message"
            onPress={onVoice}
            disabled={!onVoice}
            style={({ pressed }) => ({
              width: MIN_TOUCH,
              height: MIN_TOUCH,
              borderRadius: MIN_TOUCH / 2,
              alignItems: 'center',
              justifyContent: 'center',
              backgroundColor: theme.color.accentWash,
              opacity: onVoice ? (pressed ? 0.8 : 1) : 0.45,
            })}
          >
            <Waveform height={16} color={theme.color.accentInk} animated={false} />
          </Pressable>
        </Animated.View>
      )}
    </View>
  );
}
