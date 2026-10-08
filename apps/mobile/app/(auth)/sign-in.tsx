import { useRef, useState } from 'react';
import { Pressable, Text, TextInput, View } from 'react-native';
import { Link } from 'expo-router';

import { AuthShell } from '@/components/auth-shell';
import { Button, Field } from '@/components/ui';
import { useAuth } from '@/lib/auth';
import { useTheme, type as typeScale } from '@/lib/theme';

export default function SignIn() {
  const theme = useTheme();
  const { signIn } = useAuth();
  const passwordRef = useRef<TextInput>(null);

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit() {
    if (busy) return;
    setError(null);
    setBusy(true);
    try {
      await signIn(email.trim(), password);
      // No navigation here. The root navigator moves on `status`, so there is
      // exactly one place that decides which screen is correct.
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not sign in.');
    } finally {
      setBusy(false);
    }
  }

  const ready = email.trim().length > 0 && password.length > 0;

  return (
    <AuthShell
      title="Welcome back"
      subtitle="Sign in to pick up your conversations."
      footer={
        <View style={{ flexDirection: 'row', justifyContent: 'center', gap: theme.space[2] }}>
          <Text style={[typeScale.body, { color: theme.color.inkSoft }]}>New to Tok-Tok?</Text>
          <Link href="/(auth)/sign-up" asChild>
            <Pressable hitSlop={12}>
              <Text style={[typeScale.bodyMedium, { color: theme.color.accentInk }]}>
                Create an account
              </Text>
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
        returnKeyType="next"
        onSubmitEditing={() => passwordRef.current?.focus()}
        submitBehavior="submit"
      />

      <Field
        ref={passwordRef}
        label="Password"
        value={password}
        onChangeText={setPassword}
        placeholder="Your password"
        autoCapitalize="none"
        autoComplete="current-password"
        secureTextEntry
        returnKeyType="go"
        onSubmitEditing={() => void submit()}
        error={error}
      />

      <Button label="Sign in" onPress={() => void submit()} loading={busy} disabled={!ready} />

      {/* Below the button rather than beside the field: it is the thing you
          reach for *after* the password did not work, and putting it next to
          the input invites a tap meant for the keyboard. */}
      <Link href="/(auth)/forgot-password" asChild>
        <Pressable hitSlop={12} style={{ alignSelf: 'center' }}>
          <Text style={[typeScale.body, { color: theme.color.inkSoft }]}>
            Forgotten your password?
          </Text>
        </Pressable>
      </Link>
    </AuthShell>
  );
}
