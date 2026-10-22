/**
 * Who was that voice.
 *
 * A transcript can tell two voices apart and cannot say whose they are, so
 * this is the one screen that asks. One sheet per label: the person taps
 * `Speaker 2` in the transcript and says who it was, which is a smaller
 * decision than a form listing every voice at once and is the only one they
 * are thinking about at that moment.
 *
 * The list is their address book, most-talked-to first — the server already
 * orders it that way, and the person who was in the meeting is nearly always
 * near the top. "Me" is pinned above it because that is the question this
 * feature is named after and it is the one answer that changes who a task
 * belongs to in the opposite direction from all the others.
 *
 * There is no people search anywhere in this product on purpose (a fuzzy
 * search over every account is a way to enumerate the user base), so somebody
 * who is not in the address book is named as free text instead. Their words
 * still get a name above them, and the task stays with the person who made
 * the recording — which is the honest answer, since somebody with no account
 * has no list to put it on.
 */
import { useEffect, useState } from 'react';
import { Pressable, ScrollView, Text, TextInput, View } from 'react-native';
import Animated, { FadeIn, SlideInDown, SlideOutDown } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Avatar, Button } from '@/components/ui';
import { api } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { bottomInset, useKeyboardHeight } from '@/lib/keyboard';
import type { Speaker } from '@/lib/speakers';
import { useTheme, type as typeScale } from '@/lib/theme';

interface Person {
  user_id: string;
  display_name: string;
}

export type SpeakerChoice = {
  user_id?: string | null;
  name?: string | null;
} | null;

export function SpeakerSheet({
  label,
  current,
  busy,
  onChoose,
  onClose,
}: {
  /** The transcript's own label, which is what the person tapped. */
  label: string;
  current?: Speaker;
  busy?: boolean;
  /** `null` clears this voice. */
  onChoose: (choice: SpeakerChoice) => void;
  onClose: () => void;
}) {
  const theme = useTheme();
  const insets = useSafeAreaInsets();
  const keyboard = useKeyboardHeight();
  const { user } = useAuth();

  const [people, setPeople] = useState<Person[]>([]);
  const [naming, setNaming] = useState(false);
  const [typed, setTyped] = useState(current?.user_id ? '' : (current?.name ?? ''));

  useEffect(() => {
    let live = true;
    void (async () => {
      try {
        const result = await api.GET('/v1/contacts', {});
        if (live && result.data) {
          setPeople(
            result.data.contacts.map((contact) => ({
              user_id: contact.user_id,
              // The name they gave this person wins over the one that person
              // chose: it is what the owner of the recording calls them, and
              // this list only ever appears to them.
              display_name: contact.nickname || contact.display_name,
            })),
          );
        }
      } catch {
        // An empty list, which still offers Me and a typed name. Nothing
        // here is worth an error message: the sheet is usable without it.
      }
    })();
    return () => {
      live = false;
    };
  }, []);

  const selectedMe = current?.is_me === true;

  return (
    <View style={{ position: 'absolute', inset: 0, justifyContent: 'flex-end' }}>
      <Animated.View entering={FadeIn.duration(180)} style={{ position: 'absolute', inset: 0 }}>
        <Pressable
          accessibilityLabel="Dismiss"
          onPress={onClose}
          style={{ flex: 1, backgroundColor: 'rgba(13,27,30,0.45)' }}
        />
      </Animated.View>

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
              paddingBottom: bottomInset({ keyboard, safeArea: insets.bottom }) + theme.space[6],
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

          <View style={{ gap: theme.space[1] }}>
            <Text style={[typeScale.heading, { color: theme.color.ink }]}>Who is {label}?</Text>
            <Text style={[typeScale.label, { color: theme.color.inkSoft }]}>
              Tok-Tok can hear that the voices are different. It cannot know whose they are.
            </Text>
          </View>

          {naming ? (
            <View style={{ gap: theme.space[3] }}>
              <TextInput
                autoFocus
                value={typed}
                onChangeText={setTyped}
                placeholder="Their name"
                placeholderTextColor={theme.color.inkSoft}
                maxLength={120}
                onSubmitEditing={() => typed.trim() && onChoose({ name: typed.trim() })}
                style={[
                  typeScale.body,
                  {
                    minHeight: 48,
                    color: theme.color.ink,
                    backgroundColor: theme.color.ground,
                    borderRadius: theme.radius.md,
                    borderWidth: 1,
                    borderColor: theme.color.rule,
                    paddingHorizontal: theme.space[4],
                  },
                ]}
              />
              <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
                Their words will show this name. Anything they agreed to stays on your list —
                somebody who is not on Tok-Tok has no list of their own.
              </Text>
              <Button
                label="Save"
                onPress={() => typed.trim() && onChoose({ name: typed.trim() })}
                disabled={!typed.trim() || busy}
              />
              <Button label="Back" variant="ghost" onPress={() => setNaming(false)} />
            </View>
          ) : (
            <>
              <ScrollView
                style={{ maxHeight: 320 }}
                contentContainerStyle={{ gap: theme.space[2] }}
                keyboardShouldPersistTaps="handled"
              >
                <Choice
                  name={user?.display_name ? `Me (${user.display_name})` : 'Me'}
                  initial={user?.display_name ?? 'Me'}
                  selected={selectedMe}
                  disabled={busy}
                  onPress={() =>
                    onChoose({
                      user_id: user?.id ?? null,
                      name: user?.display_name ?? null,
                    })
                  }
                />
                {people.map((person) => (
                  <Choice
                    key={person.user_id}
                    name={person.display_name}
                    initial={person.display_name}
                    selected={current?.user_id === person.user_id && !selectedMe}
                    disabled={busy}
                    onPress={() => onChoose({ user_id: person.user_id })}
                  />
                ))}
              </ScrollView>

              <View style={{ gap: theme.space[2] }}>
                <Button
                  label="Someone not on Tok-Tok"
                  variant="ghost"
                  onPress={() => setNaming(true)}
                  disabled={busy}
                />
                {/* Offered only when there is something to clear. "Not sure"
                    on a voice nobody has named is a button that does
                    nothing. */}
                {current?.name || current?.user_id ? (
                  <Button
                    label="I'm not sure"
                    variant="ghost"
                    onPress={() => onChoose(null)}
                    disabled={busy}
                  />
                ) : null}
              </View>
            </>
          )}
        </Animated.View>
      </View>
    </View>
  );
}

function Choice({
  name,
  initial,
  selected,
  disabled,
  onPress,
}: {
  name: string;
  initial: string;
  selected: boolean;
  disabled?: boolean;
  onPress: () => void;
}) {
  const theme = useTheme();

  return (
    <Pressable
      accessibilityRole="radio"
      accessibilityState={{ selected, disabled: Boolean(disabled) }}
      accessibilityLabel={name}
      onPress={onPress}
      disabled={disabled}
      style={{
        minHeight: 48,
        flexDirection: 'row',
        alignItems: 'center',
        gap: theme.space[3],
        paddingHorizontal: theme.space[4],
        borderRadius: theme.radius.lg,
        borderWidth: 1,
        borderColor: selected ? theme.color.accent : theme.color.rule,
        backgroundColor: selected ? theme.color.accentWash : theme.color.surface,
        opacity: disabled ? 0.6 : 1,
      }}
    >
      <Avatar name={initial} size={32} />
      <Text style={[typeScale.body, { color: theme.color.ink, flex: 1 }]} numberOfLines={1}>
        {name}
      </Text>
    </Pressable>
  );
}
