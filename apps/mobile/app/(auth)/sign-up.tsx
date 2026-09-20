import { useEffect, useRef, useState } from 'react';
import { Pressable, Text, TextInput, View } from 'react-native';
import { Link } from 'expo-router';

import { AuthShell } from '@/components/auth-shell';
import { LanguagePicker, useLanguages } from '@/components/language-picker';
import { Button, Field } from '@/components/ui';
import { useAuth } from '@/lib/auth';
import { useTheme, type as typeScale } from '@/lib/theme';

/** Mirrors the server's `Password` constraint, so the rejection happens here. */
const MIN_PASSWORD = 10;

export default function SignUp() {
  const theme = useTheme();
  const { signUp } = useAuth();
  const { languages, defaultTag } = useLanguages();

  const emailRef = useRef<TextInput>(null);
  const passwordRef = useRef<TextInput>(null);

  const [displayName, setDisplayName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [language, setLanguage] = useState(defaultTag);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // The default arrives with the languages fetch, after first render. Only
  // adopt it while the user has not chosen for themselves.
  const touched = useRef(false);
  useEffect(() => {
    if (!touched.current) setLanguage(defaultTag);
  }, [defaultTag]);

  async function submit() {
    if (busy) return;
    setError(null);

    if (password.length < MIN_PASSWORD) {
      // Said before the request rather than after: a round trip to be told
      // the password is short is a round trip that did not need to happen.
      setError(`Use at least ${MIN_PASSWORD} characters.`);
      return;
    }

    setBusy(true);
    try {
      await signUp({
        email: email.trim(),
        password,
        displayName: displayName.trim(),
        preferredLanguage: language,
      });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not create the account.');
    } finally {
      setBusy(false);
    }
  }

  const ready =
    displayName.trim().length > 0 && email.trim().length > 0 && password.length >= MIN_PASSWORD;

  return (
    <AuthShell
      title="Speak, and it knows who you meant."
      subtitle="Create an account to start routing messages by voice."
      footer={
        <View style={{ flexDirection: 'row', justifyContent: 'center', gap: theme.space[2] }}>
          <Text style={[typeScale.body, { color: theme.color.inkSoft }]}>
            Already have an account?
          </Text>
          <Link href="/(auth)/sign-in" asChild>
            <Pressable hitSlop={12}>
              <Text style={[typeScale.bodyMedium, { color: theme.color.accentInk }]}>Sign in</Text>
            </Pressable>
          </Link>
        </View>
      }
    >
      <Field
        label="Your name"
        value={displayName}
        onChangeText={setDisplayName}
        placeholder="How people will see you"
        autoCapitalize="words"
        autoComplete="name"
        returnKeyType="next"
        onSubmitEditing={() => emailRef.current?.focus()}
        submitBehavior="submit"
      />

      <Field
        ref={emailRef}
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
        placeholder="At least 10 characters"
        autoCapitalize="none"
        autoComplete="new-password"
        secureTextEntry
        returnKeyType="go"
        onSubmitEditing={() => void submit()}
        hint="Length beats punctuation. A short phrase you will remember is fine."
        error={error}
      />

      <LanguagePicker
        languages={languages}
        value={language}
        onChange={(tag) => {
          touched.current = true;
          setLanguage(tag);
        }}
      />

      <Button
        label="Create account"
        onPress={() => void submit()}
        loading={busy}
        disabled={!ready}
      />
    </AuthShell>
  );
}
