/**
 * You.
 *
 * Reads `GET /v1/users/me` and writes back with PATCH — the same endpoints the
 * web profile page uses, including `name_variants`, which exists because voice
 * routing checks those too. Someone whose name is said three different ways
 * gets found by all three, and this is where they say so.
 */
import { useCallback, useEffect, useState } from 'react';
import {
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  Text,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import Animated, { FadeIn, FadeInDown } from 'react-native-reanimated';

import { LanguagePicker, useLanguages } from '@/components/language-picker';
import { Avatar, Button, Field, Screen, Skeleton } from '@/components/ui';
import { api, errorMessage } from '@/lib/api';
import { AlarmSettings } from '@/components/alarm-settings';
import { AnnouncementSettings } from '@/components/announcement-settings';
import { OpenTaskSettings, ReplyWaitSettings } from '@/components/open-task-settings';
import { AppLockSettingsPanel } from '@/components/app-lock-settings';
import { BuildInfo } from '@/components/build-info';
import { CallRecordingProbe } from '@/components/call-recording-probe';
import { NotificationHealth } from '@/components/notification-health';
import { PlacesSettings } from '@/components/places-settings';
import { useAuth, type CurrentUser } from '@/lib/auth';
import { useTheme, type as typeScale } from '@/lib/theme';

/**
 * The server's own shape, not a copy of it.
 *
 * This was a hand-written interface listing six of `OwnProfile`'s fields,
 * reached through `as unknown as Profile` — so it compiled whatever the
 * server actually returned, and went stale the moment the profile grew a
 * field. It did: `first_name` and `last_name` arrived and this screen could
 * not see them, while the cast kept the type-check quiet about it.
 */
type Profile = CurrentUser;

export default function ProfileScreen() {
  const theme = useTheme();
  const insets = useSafeAreaInsets();
  const { signOut, updateUser } = useAuth();
  const { languages } = useLanguages();

  const [profile, setProfile] = useState<Profile | null>(null);
  // Two halves, not one name. The first is what gets shown; the full name
  // is what tells this person apart from anybody sharing their first name —
  // see `core/person_names.py` on the server. `display_name` is derived
  // there and is not editable here any more.
  const [firstName, setFirstName] = useState('');
  const [lastName, setLastName] = useState('');
  const [statusText, setStatusText] = useState('');
  const [language, setLanguage] = useState('en-IN');
  const [variants, setVariants] = useState('');
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const { data } = await api.GET('/v1/users/me');
      if (!data) return;
      const next = data;
      setProfile(next);
      setFirstName(next.first_name);
      setLastName(next.last_name ?? '');
      setStatusText(next.status_text ?? '');
      setLanguage(next.preferred_language);
      setVariants(next.name_variants.join(', '));
    } catch {
      // Nothing to show is better than a half-populated form that would
      // overwrite the server with blanks on save.
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    if (saving) return;
    setSaving(true);
    setError(null);
    setSaved(false);
    try {
      const { data, error: failure } = await api.PATCH('/v1/users/me', {
        body: {
          first_name: firstName.trim(),
          // Null, not omitted, when blank. Omitting means "leave it alone"
          // on this endpoint, and somebody clearing a surname they do not
          // have is trying to do the opposite of leaving it alone.
          last_name: lastName.trim() || null,
          status_text: statusText.trim() || null,
          preferred_language: language,
          name_variants: variants
            .split(',')
            .map((v) => v.trim())
            .filter(Boolean),
        },
      });
      if (failure || !data) {
        setError(errorMessage(failure, 'Could not save your profile.'));
        return;
      }
      const next = data;
      setProfile(next);
      // Push the parts the rest of the app renders back into the session, so
      // the change is visible without a reload.
      updateUser({
        display_name: next.display_name,
        preferred_language: next.preferred_language,
      });
      setSaved(true);
    } catch {
      setError('Cannot reach Tok-Tok. Check your connection.');
    } finally {
      setSaving(false);
    }
  }

  if (!profile) {
    return (
      <Screen>
        <View style={{ paddingTop: insets.top + theme.space[6], paddingHorizontal: theme.space[5], gap: theme.space[5] }}>
          <Skeleton width={72} height={72} radius={36} />
          <Skeleton width="60%" height={20} />
          <Skeleton width="100%" height={48} radius={theme.radius.md} />
          <Skeleton width="100%" height={48} radius={theme.radius.md} />
        </View>
      </Screen>
    );
  }

  const dirty =
    firstName.trim() !== profile.first_name ||
    lastName.trim() !== (profile.last_name ?? '') ||
    statusText.trim() !== (profile.status_text ?? '') ||
    language !== profile.preferred_language ||
    variants !== profile.name_variants.join(', ');

  return (
    <Screen>
      <KeyboardAvoidingView
        style={{ flex: 1 }}
        behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
      >
        <ScrollView
          contentContainerStyle={{
            paddingTop: insets.top + theme.space[6],
            paddingHorizontal: theme.space[5],
            paddingBottom: theme.space[12],
            gap: theme.space[6],
          }}
          keyboardShouldPersistTaps="handled"
          showsVerticalScrollIndicator={false}
        >
          <Animated.View
            entering={FadeInDown.duration(380)}
            style={{ alignItems: 'center', gap: theme.space[3] }}
          >
            <Avatar name={profile.display_name} size={84} />
            <View style={{ alignItems: 'center', gap: 2 }}>
              <Text style={[typeScale.title, { color: theme.color.ink }]}>
                {profile.display_name}
              </Text>
              {profile.email && (
                <Text style={[typeScale.label, { color: theme.color.inkSoft }]}>
                  {profile.email}
                </Text>
              )}
            </View>
          </Animated.View>

          <Animated.View entering={FadeInDown.delay(80).duration(380)} style={{ gap: theme.space[5] }}>
            <Field
              label="First name"
              value={firstName}
              onChangeText={setFirstName}
              autoCapitalize="words"
            />

            <Field
              label="Last name"
              value={lastName}
              onChangeText={setLastName}
              placeholder="Leave blank if you only have one name"
              autoCapitalize="words"
            />

            <Field
              label="Status"
              value={statusText}
              onChangeText={setStatusText}
              placeholder="What you're up to"
            />

            <LanguagePicker languages={languages} value={language} onChange={setLanguage} />
            <Text style={[typeScale.caption, { color: theme.color.inkSoft, marginTop: -theme.space[3] }]}>
              Messages, voice notes, recordings and document summaries all come back in
              this language. People still see what you wrote in yours.
            </Text>

            <Field
              label="Other ways people say your name"
              value={variants}
              onChangeText={setVariants}
              placeholder="Abhi, Abhilash G"
              autoCapitalize="words"
              hint="Comma separated. Voice routing checks these too, so a name said differently still reaches you."
              error={error}
            />
          </Animated.View>

          <Animated.View entering={FadeInDown.delay(150).duration(380)} style={{ gap: theme.space[3] }}>
            <Button
              label={saved && !dirty ? 'Saved' : 'Save changes'}
              onPress={() => void save()}
              loading={saving}
              disabled={!dirty}
            />
            {saved && !dirty && (
              <Animated.Text
                entering={FadeIn.duration(200)}
                style={[typeScale.caption, { color: theme.color.success, textAlign: 'center' }]}
              >
                Your profile is up to date.
              </Animated.Text>
            )}
            {/* Above sign-out, below the profile fields: a preference, not
                an identity detail, and sign-out stays last because it is
                the one thing on this screen you cannot undo by scrolling
                back up. */}
            {/* First of the panels, because it is the one that answers the
                question people arrive with: why a task said nothing. On the
                account rather than this phone — it decides whether the
                server sends anything at all, and two phones disagreeing
                would mean one of them silently never rang. */}
            {profile && (
              <OpenTaskSettings
                value={profile.open_task_reminders}
                onChanged={(next) =>
                  setProfile({ ...profile, open_task_reminders: next })
                }
              />
            )}
            {/* Directly below, because they are the same four choices and
                the pair is the whole answer to "when does Tok-Tok speak".
                Separate controls because the second one buzzes somebody
                else's phone, and burying that inside a setting labelled
                "open tasks" is how a person discovers they have been
                chasing a friend every fifteen minutes. */}
            {profile && (
              <ReplyWaitSettings
                value={profile.reply_wait}
                onChanged={(next) => setProfile({ ...profile, reply_wait: next })}
              />
            )}
            <AnnouncementSettings />
            {/* Next to announcements because both are about sound, and
                separate because they are different features — somebody
                wondering why a reminder stopped should not have to look
                under spoken announcements to find it. Renders nothing on a
                build with no native ringer, where the duration is whatever
                the bundled sound's length is and cannot be changed. */}
            <AlarmSettings />
            {/* A diagnostic, not a setting: whether this phone lets apps hear
                anything during a call. It decides whether in-app call
                recording is worth finishing on this hardware, and it stays
                because a firmware update can change the answer. */}
            <CallRecordingProbe />
            {/* Below announcements and above sign-out. A lock is a
                preference like the others, and sign-out stays last. */}
            <AppLockSettingsPanel />
            {/* Last of the panels and still above sign-out. Places are the
                only setting here that is about the world rather than the
                phone, and they are the one somebody comes looking for after
                a task has asked for a place it does not have. */}
            <PlacesSettings />
            {/* Beside the build info, and for the same reason: nobody comes
                looking for either until something is wrong. This is the
                screen that answers "why was it silent" without a USB cable,
                which is a question this project has asked five times. */}
            <NotificationHealth />
            {/* Last, below every setting and above sign-out. Nobody comes
                looking for it until something is wrong, and when they do it
                is the first thing worth reading. */}
            <BuildInfo />
            <Button label="Sign out" variant="ghost" onPress={() => void signOut()} />
          </Animated.View>
        </ScrollView>
      </KeyboardAvoidingView>
    </Screen>
  );
}
