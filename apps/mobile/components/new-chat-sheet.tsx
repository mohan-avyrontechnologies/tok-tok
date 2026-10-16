/**
 * Start a conversation.
 *
 * Two steps on the server, one on screen: add the person to your address book
 * by email, then open the direct conversation with them. `POST /v1/contacts`
 * is idempotent — adding someone twice is the same address book — so this is
 * safe to run for a contact you already have, which is what lets one field do
 * both jobs.
 *
 * A sheet rather than a screen. It is a single field and a button, and pushing
 * a whole route for that costs a back navigation to undo.
 */
import { useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { bottomInset, useKeyboardHeight } from '@/lib/keyboard';
import Animated, { FadeIn, SlideInDown, SlideOutDown } from 'react-native-reanimated';

import { Button, Field } from '@/components/ui';
import { api, errorMessage } from '@/lib/api';
import { useTheme, type as typeScale } from '@/lib/theme';

export function NewChatSheet({
  onClose,
  onOpened,
  onWantGroup,
}: {
  onClose: () => void;
  onOpened: (conversationId: string) => void;
  /**
   * Switch to making a group instead.
   *
   * Groups hang off this sheet rather than off a third button in the header,
   * because talking to one person is overwhelmingly the common case and it
   * should keep the shortest path. One extra tap for the rarer thing beats
   * three buttons where there were two.
   */
  onWantGroup?: () => void;
}) {
  const theme = useTheme();
  const insets = useSafeAreaInsets();
  const keyboard = useKeyboardHeight();

  const [email, setEmail] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function start() {
    if (busy) return;
    setError(null);
    setBusy(true);
    try {
      const contact = await api.POST('/v1/contacts', { body: { email: email.trim() } });
      if (contact.error || !contact.data) {
        setError(errorMessage(contact.error, 'No Tok-Tok account uses that email address.'));
        return;
      }

      const direct = await api.POST('/v1/conversations/direct', {
        body: { user_id: contact.data.user_id },
      });
      if (direct.error || !direct.data) {
        setError(errorMessage(direct.error, 'Could not open that conversation.'));
        return;
      }

      onOpened(direct.data.id);
    } catch {
      setError('Cannot reach Tok-Tok. Check your connection.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <View style={{ position: 'absolute', inset: 0, justifyContent: 'flex-end' }}>
      <Animated.View entering={FadeIn.duration(180)} style={{ position: 'absolute', inset: 0 }}>
        <Pressable
          accessibilityLabel="Dismiss"
          onPress={onClose}
          style={{ flex: 1, backgroundColor: 'rgba(13,27,30,0.45)' }}
        />
      </Animated.View>

      {/* The sheet clears the keyboard by padding its own bottom — the same
          `max(keyboard, safe area)` the composer uses, for the same reason
          the thread screen needed it: a `KeyboardAvoidingView` with no
          behavior on Android avoids nothing, and edge-to-edge took away the
          resizing window it had been relying on. */}
      <View>
        <Animated.View
          entering={SlideInDown.springify().damping(34).stiffness(320)}
          exiting={SlideOutDown.duration(180)}
          style={[
            {
              backgroundColor: theme.color.surface,
              borderTopLeftRadius: theme.radius.xl,
              borderTopRightRadius: theme.radius.xl,
              padding: theme.space[6],
              paddingBottom:
                bottomInset({ keyboard, safeArea: insets.bottom }) + theme.space[6],
              gap: theme.space[5],
            },
            theme.shadow.sheet,
          ]}
        >
          {/* The grabber is the affordance that says this can be dismissed. */}
          <View
            style={{
              alignSelf: 'center',
              width: 36,
              height: 4,
              borderRadius: 2,
              backgroundColor: theme.color.rule,
            }}
          />

          <View style={{ gap: theme.space[1] }}>
            <Text style={[typeScale.heading, { color: theme.color.ink }]}>New conversation</Text>
            <Text style={[typeScale.label, { color: theme.color.inkSoft }]}>
              Enter the email address of someone on Tok-Tok.
            </Text>
          </View>

          <Field
            label="Email"
            value={email}
            onChangeText={setEmail}
            placeholder="them@example.com"
            autoCapitalize="none"
            keyboardType="email-address"
            inputMode="email"
            autoFocus
            returnKeyType="go"
            onSubmitEditing={() => void start()}
            error={error}
          />

          <View style={{ flexDirection: 'row', gap: theme.space[3] }}>
            <Button label="Cancel" variant="ghost" onPress={onClose} style={{ flex: 1 }} />
            <Button
              label="Start"
              onPress={() => void start()}
              loading={busy}
              disabled={email.trim().length === 0}
              style={{ flex: 1 }}
            />
          </View>

          {onWantGroup && (
            <Pressable
              accessibilityRole="button"
              onPress={onWantGroup}
              hitSlop={10}
              style={{ alignSelf: 'center' }}
            >
              <Text style={[typeScale.label, { color: theme.color.accentInk }]}>
                Create or join a group instead
              </Text>
            </Pressable>
          )}
        </Animated.View>
      </View>
    </View>
  );
}
