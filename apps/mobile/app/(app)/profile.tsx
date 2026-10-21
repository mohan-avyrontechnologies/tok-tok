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
import { AppLockSettingsPanel } from '@/components/app-lock-settings';
import { BuildInfo } from '@/components/build-info';
import { NotificationHealth } from '@/components/notification-health';
import { PlacesSettings } from '@/components/places-settings';
import { useAuth } from '@/lib/auth';
import { useTheme, type as typeScale } from '@/lib/theme';

interface Profile {
  id: string;
  display_name: string;
  status_text: string | null;
  preferred_language: string;
  email: string | null;
  name_variants: string[];
}

export default function ProfileScreen() {
  const theme = useTheme();
  const insets = useSafeAreaInsets();
  const { signOut, updateUser } = useAuth();
  const { languages } = useLanguages();

  const [profile, setProfile] = useState<Profile | null>(null);
  const [displayName, setDisplayName] = useState('');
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
      const next = data as unknown as Profile;
      setProfile(next);
      setDisplayName(next.display_name);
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
          display_name: displayName.trim(),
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
      const next = data as unknown as Profile;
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
    displayName.trim() !== profile.display_name ||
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
            <Field label="Your name" value={displayName} onChangeText={setDisplayName} />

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
            <AnnouncementSettings />
            {/* Next to announcements because both are about sound, and
                separate because they are different features — somebody
                wondering why a reminder stopped should not have to look
                under spoken announcements to find it. Renders nothing on a
                build with no native ringer, where the duration is whatever
                the bundled sound's length is and cannot be changed. */}
            <AlarmSettings />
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
