/**
 * Asking for a reset link, on a phone.
 *
 * Android had no password recovery at all until now — the web app at least
 * pointed at an administrator, and this screen simply did not exist, so
 * somebody locked out of the phone app had to find a browser.
 *
 * ## The success message is vague on purpose
 *
 * "If that address has an account" rather than "sent". The server answers 202
 * whether or not it knows the address, because distinguishing them would turn
 * the endpoint into a membership oracle — feed it a list, learn which addresses
 * belong to real people here. This screen must not improve on that: a cheerful
 * "check your inbox!" would reintroduce the leak by implying a mail exists.
 *
 * English only, like every other screen in this app. See `notes.tsx` for why.
 */
import { useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import { Link, useRouter } from 'expo-router';

import { AuthShell } from '@/components/auth-shell';
import { Button, Field } from '@/components/ui';
import { api, errorMessage } from '@/lib/api';
import { useTheme, type as typeScale } from '@/lib/theme';

/** How long the link lasts, as the server mints it. */
const LINK_HOURS = 24;

export default function ForgotPassword() {
  const theme = useTheme();
  const router = useRouter();

  const [email, setEmail] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [asked, setAsked] = useState(false);

  async function submit() {
    if (busy) return;
    setError(null);
    setBusy(true);
    try {
      const { error: failed } = await api.POST('/v1/auth/password/forgot', {
        body: { email: email.trim() },
      });
      if (failed) {
        // 502 means the relay is broken and 422 means the address is
        // malformed. Both are worth saying: waiting on a mail that was never
        // coming is worse than being told it failed.
        setError(errorMessage(failed, 'Could not send that. Try again shortly.'));
        return;
      }
      setAsked(true);
    } catch {
      setError('Could not reach Tok-Tok. Check your connection.');
    } finally {
      setBusy(false);
    }
  }

  const ready = email.trim().length > 0;

  if (asked) {
    return (
      <AuthShell
        title="Check your email"
        subtitle={`If that address has a Tok-Tok account, a link is on its way. It works once and expires in ${LINK_HOURS} hours.`}
      >
        <Text style={[typeScale.body, { color: theme.color.inkSoft }]}>
          Nothing arrived? Check the address you typed, and your spam folder.
        </Text>
        <Button label="Back to sign in" onPress={() => router.replace('/(auth)/sign-in')} />
      </AuthShell>
    );
  }

  return (
    <AuthShell
      title="Reset your password"
      subtitle="Tell us the address you signed up with and we will send you a link."
      footer={
        <View style={{ flexDirection: 'row', justifyContent: 'center', gap: theme.space[2] }}>
          <Text style={[typeScale.body, { color: theme.color.inkSoft }]}>Remembered it?</Text>
          <Link href="/(auth)/sign-in" asChild>
            <Pressable hitSlop={12}>
              <Text style={[typeScale.bodyMedium, { color: theme.color.accentInk }]}>Sign in</Text>
            </Pressable>
          </Link>
        </View>
      }
    >
      <Field
        label="Email"
        value={email}
        onChangeText={setEmail}
        placeholder="you@example.com"
        autoCapitalize="none"
        autoComplete="email"
        keyboardType="email-address"
        inputMode="email"
        returnKeyType="go"
        onSubmitEditing={() => void submit()}
        error={error}
      />

      <Button
        label="Send me a link"
        onPress={() => void submit()}
        loading={busy}
        disabled={!ready}
      />
    </AuthShell>
  );
}
