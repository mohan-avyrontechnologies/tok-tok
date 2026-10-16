/**
 * Start a group, or join one you were invited to.
 *
 * Two modes in one sheet, the same pairing the web's `NewGroupDialog` uses.
 * They belong together because they are the two answers to "I want to be in a
 * group with these people" — one where you have the people, one where somebody
 * else already made the group.
 *
 * ## Why creating a group costs N+1 requests
 *
 * There is no fuzzy people search in this product, by design: you reach somebody
 * by knowing their address. So each address is resolved to a user through
 * `POST /v1/contacts`, which is idempotent — adding someone already in your
 * address book is the same address book — and the resulting ids go to
 * `POST /v1/groups`. Resolving them one at a time is slower than a batch
 * endpoint would be, and it is what lets the sheet name the address that failed
 * rather than saying "one of these is wrong".
 *
 * ## Why a bad address stops everything
 *
 * A typo'd address aborts before the group is created, rather than creating it
 * without that person. Creating a half-populated group and reporting an error is
 * the worst of both: the group exists, so a retry makes a second one, and the
 * person who was silently left out does not know they are missing.
 */
import { useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { bottomInset, useKeyboardHeight } from '@/lib/keyboard';
import Animated, { FadeIn, SlideInDown, SlideOutDown } from 'react-native-reanimated';

import { Button, Field } from '@/components/ui';
import { api, errorMessage } from '@/lib/api';
import { MAX_GROUP_MEMBERS, MAX_TITLE_LENGTH, parseEmails, titleProblem } from '@/lib/groups';
import { useTheme, type as typeScale } from '@/lib/theme';

type Mode = 'create' | 'join';

/**
 * The input cap, one character above the server's limit.
 *
 * Deliberately not `MAX_TITLE_LENGTH` itself: capping the field at exactly the
 * limit turns a too-long name into a silently truncated one, and the person
 * never learns their name was shortened. One over lets `titleProblem` say so.
 */
const TITLE_INPUT_CAP = MAX_TITLE_LENGTH + 1;

export function NewGroupSheet({
  onClose,
  onOpened,
}: {
  onClose: () => void;
  /** Called with the conversation id once a group exists and we are in it. */
  onOpened: (conversationId: string) => void;
}) {
  const theme = useTheme();
  const insets = useSafeAreaInsets();
  const keyboard = useKeyboardHeight();

  const [mode, setMode] = useState<Mode>('create');
  const [title, setTitle] = useState('');
  const [emails, setEmails] = useState('');
  const [code, setCode] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function create() {
    if (busy) return;
    const problem = titleProblem(title);
    if (problem) {
      setError(problem);
      return;
    }

    const addresses = parseEmails(emails);
    // +1 for you. The server counts the creator, so checking only the invited
    // list would let a group be one person over the limit.
    if (addresses.length + 1 > MAX_GROUP_MEMBERS) {
      setError(`A group can hold at most ${MAX_GROUP_MEMBERS} people.`);
      return;
    }

    setError(null);
    setBusy(true);
    try {
      const memberIds: string[] = [];
      for (const email of addresses) {
        const contact = await api.POST('/v1/contacts', { body: { email } });
        if (contact.error || !contact.data) {
          // Named, not counted. "One of these addresses is wrong" leaves them
          // to find it themselves.
          setError(`No Tok-Tok account uses ${email}.`);
          return;
        }
        memberIds.push(contact.data.user_id);
      }

      const created = await api.POST('/v1/groups', {
        body: { title: title.trim(), member_ids: memberIds },
      });
      if (created.error || !created.data) {
        setError(errorMessage(created.error, 'Could not create the group.'));
        return;
      }
      onOpened(created.data.id);
    } catch {
      setError('Cannot reach Tok-Tok. Check your connection.');
    } finally {
      setBusy(false);
    }
  }

  async function join() {
    if (busy) return;
    const value = code.trim();
    if (!value) return;

    setError(null);
    setBusy(true);
    try {
      const joined = await api.POST('/v1/groups/join', { body: { code: value } });
      if (joined.error || !joined.data) {
        setError(errorMessage(joined.error, 'That invite link is not valid any more.'));
        return;
      }
      // Already a member counts as success: the server returns the conversation
      // either way, and being told "you are already in it" instead of being
      // taken there would be a dead end.
      onOpened(joined.data.id);
    } catch {
      setError('Cannot reach Tok-Tok. Check your connection.');
    } finally {
      setBusy(false);
    }
  }

  const ready = mode === 'create' ? title.trim().length > 0 : code.trim().length > 0;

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
          <View
            style={{
              alignSelf: 'center',
              width: 36,
              height: 4,
              borderRadius: 2,
              backgroundColor: theme.color.rule,
            }}
          />

          <Text style={[typeScale.heading, { color: theme.color.ink }]}>
            {mode === 'create' ? 'New group' : 'Join a group'}
          </Text>

          {/* A segmented control rather than two buttons: these are two states
              of one sheet, and the selected one has to be obvious because the
              fields below change with it. */}
          <View
            style={{
              flexDirection: 'row',
              gap: theme.space[1],
              padding: theme.space[1],
              borderRadius: theme.radius.md,
              backgroundColor: theme.color.ground,
            }}
          >
            {(['create', 'join'] as const).map((value) => {
              const active = mode === value;
              return (
                <Pressable
                  key={value}
                  accessibilityRole="button"
                  accessibilityState={{ selected: active }}
                  onPress={() => {
                    setMode(value);
                    setError(null);
                  }}
                  style={{
                    flex: 1,
                    paddingVertical: theme.space[2],
                    borderRadius: theme.radius.sm,
                    alignItems: 'center',
                    backgroundColor: active ? theme.color.surface : 'transparent',
                  }}
                >
                  <Text
                    style={[
                      typeScale.bodyMedium,
                      { color: active ? theme.color.ink : theme.color.inkSoft },
                    ]}
                  >
                    {value === 'create' ? 'Create' : 'Join by code'}
                  </Text>
                </Pressable>
              );
            })}
          </View>

          {mode === 'create' ? (
            <>
              <Field
                label="Group name"
                value={title}
                onChangeText={setTitle}
                placeholder="Payments"
                autoFocus
                maxLength={TITLE_INPUT_CAP}
                returnKeyType="next"
              />
              <Field
                label="Add people"
                value={emails}
                onChangeText={setEmails}
                placeholder="them@example.com, someone@example.com"
                autoCapitalize="none"
                keyboardType="email-address"
                inputMode="email"
                multiline
                hint="Email addresses, separated by commas. You can add more later."
                error={error}
              />
            </>
          ) : (
            <Field
              label="Invite code"
              value={code}
              onChangeText={setCode}
              placeholder="Paste the code you were sent"
              autoCapitalize="none"
              autoCorrect={false}
              autoFocus
              returnKeyType="go"
              onSubmitEditing={() => void join()}
              error={error}
            />
          )}

          <View style={{ flexDirection: 'row', gap: theme.space[3] }}>
            <Button label="Cancel" variant="ghost" onPress={onClose} style={{ flex: 1 }} />
            <Button
              label={mode === 'create' ? 'Create' : 'Join'}
              onPress={() => void (mode === 'create' ? create() : join())}
              loading={busy}
              disabled={!ready}
              style={{ flex: 1 }}
            />
          </View>
        </Animated.View>
      </View>
    </View>
  );
}
