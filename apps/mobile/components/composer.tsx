/**
 * The mobile composer.
 *
 * Three things this has to get right, in the order people notice them:
 *
 *   1. It must sit above the keyboard, always, and it now does that itself.
 *      The thread screen used to own the lift with a KeyboardAvoidingView,
 *      which on Android was passed no behavior at all and therefore avoided
 *      nothing once edge-to-edge stopped the window being resized — the
 *      composer sat behind the keys with its top edge showing. The thing
 *      that must clear the keyboard is the right thing to own the clearing,
 *      so the bottom padding is `max(keyboard, safe area)` here: the gesture
 *      bar when the keyboard is down, the keyboard when it is up, and never
 *      both added together. See `lib/keyboard.ts`.
 *   2. It must grow with the text and then stop. An input that grows without
 *      limit eventually hides the conversation it belongs to.
 *   3. The send and microphone controls swap in place rather than sitting side
 *      by side, because the one you want is always decided by whether there is
 *      text — showing both means one of them is always wrong.
 *
 * The microphone is wired to its own affordance but not to a recorder yet:
 * voice routing already exists as `POST /v1/ai/transcribe` and `/v1/ai/route`,
 * and this app will call those rather than growing a second implementation.
 *
 * It also serves as the editor for a message already sent, which is why the
 * `editing` prop exists and why the banner it draws is not optional — see that
 * prop's own note.
 */
import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, Text, TextInput, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { bottomInset, useKeyboardHeight } from '@/lib/keyboard';
import Animated, { FadeIn, ZoomIn } from 'react-native-reanimated';

import { Waveform } from '@/components/brand';
import { MIN_TOUCH } from '@/components/ui';
import { isNoOpEdit } from '@/lib/message-revision';
import { useTheme, type as typeScale } from '@/lib/theme';

/** Beyond this the input scrolls instead of growing. */
const MAX_INPUT_HEIGHT = 120;

/** Typing pings are throttled: one per this interval, however fast they type. */
const TYPING_THROTTLE_MS = 2500;

export function Composer({
  onSend,
  onTyping,
  onVoice,
  editing,
  onSaveEdit,
  onCancelEdit,
  onAttach,
  uploading = false,
  clears = 0,
}: {
  onSend: (body: string) => void | Promise<void>;
  onTyping?: () => void;
  onVoice?: () => void;
  /**
   * The message being corrected, or null when composing a new one.
   *
   * Editing reuses this input rather than opening a modal, because that is
   * where the phone's keyboard already is and where the person already knows
   * how to type. The cost is that the composer now has two meanings, which is
   * why the banner above it is not optional: an input holding somebody's old
   * words with no explanation is an input that sends them again as a new
   * message.
   */
  editing?: { id: string; body: string } | null;
  onSaveEdit?: (id: string, body: string) => void | Promise<void>;
  onCancelEdit?: () => void;
  /**
   * Open the attach sheet.
   *
   * Separate from `onVoice`, which is not the same act: that one opens the
   * voice router, where you say who a message is for and Tok-Tok delivers it.
   * This attaches a file to the conversation already on screen.
   */
  onAttach?: () => void;
  /**
   * How much of the bottom of the screen is already cleared below this.
   *
   * The thread screen passes its tab bar's height. Without it the composer
   * pads for the gesture area a second time and leaves an empty band between
   * itself and the bar — and with the keyboard up it lifts the input a tab
   * bar's height too high. See `bottomInset`.
   */
  clears?: number;
  /** Shown instead of the paperclip while a file is on its way to storage. */
  uploading?: boolean;
}) {
  const theme = useTheme();
  const insets = useSafeAreaInsets();
  const keyboard = useKeyboardHeight();
  const [value, setValue] = useState('');
  const [height, setHeight] = useState(0);
  const lastPing = useRef(0);

  // Load the old words when an edit begins, and clear them when it ends. Keyed
  // on the id rather than on truthiness, so choosing a different message to
  // edit while one is already open replaces the draft instead of keeping the
  // first one.
  const editingId = editing?.id ?? null;
  useEffect(() => {
    setValue(editing?.body ?? '');
    setHeight(0);
    // Deliberately keyed on the id alone: including `editing` would re-run on
    // every render that rebuilds the object and throw away what they had typed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editingId]);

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

    if (editing && onSaveEdit) {
      const { id } = editing;
      // Unchanged text is a cancel, not a request. The server would accept it
      // and stamp `edited_at`, which would put "edited" on a message nobody
      // edited.
      if (isNoOpEdit(body, editing.body)) {
        onCancelEdit?.();
        return;
      }
      // Deliberately not cleared here, unlike the send path. The input is the
      // only copy of the correction, and clearing it now would lose their words
      // if the request fails. The effect above empties it when `editing` goes
      // null, which the screen does once the server has actually accepted it.
      void onSaveEdit(id, body);
      return;
    }

    // Cleared before the await so the next message can be typed immediately;
    // the optimistic bubble is already on screen by then.
    setValue('');
    setHeight(0);
    void onSend(body);
  }

  return (
    <View
      style={{
        backgroundColor: theme.color.surface,
        borderTopWidth: 1,
        borderTopColor: theme.color.ruleSoft,
      }}
    >
      {/* Not optional. Without it the input is holding old words for no visible
          reason, and the obvious reading of that is "I am writing a new
          message", which sends the correction as a second one. */}
      {editing && (
        <View
          style={{
            flexDirection: 'row',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: theme.space[2],
            paddingHorizontal: theme.space[4],
            paddingTop: theme.space[3],
          }}
        >
          <Text
            style={[typeScale.caption, { color: theme.color.accent, flexShrink: 1 }]}
            numberOfLines={1}
          >
            Editing your message
          </Text>
          <Pressable hitSlop={12} onPress={() => onCancelEdit?.()}>
            <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>Cancel</Text>
          </Pressable>
        </View>
      )}

      <View
        style={{
          flexDirection: 'row',
          alignItems: 'flex-end',
          gap: theme.space[2],
          paddingHorizontal: theme.space[3],
          paddingTop: theme.space[3],
          paddingBottom:
            bottomInset({ keyboard, safeArea: insets.bottom, cleared: clears }) +
            theme.space[3],
        }}
      >
        {/* Hidden while editing: an edit changes words that were already sent,
            and the server will not accept an attachment arriving on a `PATCH`.
            Offering it would be a control that cannot work. */}
        {onAttach && !editing && (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={uploading ? 'Sending a file' : 'Attach a file'}
            onPress={onAttach}
            disabled={uploading}
            hitSlop={8}
            style={({ pressed }) => ({
              width: MIN_TOUCH,
              height: MIN_TOUCH,
              alignItems: 'center',
              justifyContent: 'center',
              opacity: uploading ? 0.5 : pressed ? 0.6 : 1,
            })}
          >
            {uploading ? (
              <ActivityIndicator size="small" color={theme.color.inkSoft} />
            ) : (
              // A paperclip at this size is a diagonal stroke and nothing more
              // legible, so the glyph does the work. No icon font, no SVG.
              <Text style={{ fontSize: 20, color: theme.color.inkSoft }}>＋</Text>
            )}
          </Pressable>
        )}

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
              accessibilityLabel={editing ? 'Save edit' : 'Send'}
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
                  dependency, and it reads correctly at this size. A tick while
                  editing, because the same glyph for "send" and "save" is the
                  button telling you it will do the thing you are trying not to
                  do. */}
              <Text style={{ color: '#FFFFFF', fontSize: 20, marginLeft: 2, marginTop: -1 }}>
                {editing ? '✓' : '➤'}
              </Text>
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
    </View>
  );
}
