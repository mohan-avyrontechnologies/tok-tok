import { useEffect, useRef, useState } from 'react';
import { Pressable, Text, TextInput, View } from 'react-native';
import { Link } from 'expo-router';

import {
  PASSWORD_MIN_LENGTH,
  confirmationProblem,
  passwordProblem,
  passwordsReady,
} from '@toktok/contracts';

import { AuthShell } from '@/components/auth-shell';
import { LanguagePicker, useLanguages } from '@/components/language-picker';
import { Button, Field } from '@/components/ui';
import { useAuth } from '@/lib/auth';
import { useTheme, type as typeScale } from '@/lib/theme';

export default function SignUp() {
  const theme = useTheme();
  const { signUp } = useAuth();
  const { languages, defaultTag } = useLanguages();

  const lastNameRef = useRef<TextInput>(null);
  const emailRef = useRef<TextInput>(null);
  const passwordRef = useRef<TextInput>(null);
  const confirmRef = useRef<TextInput>(null);

  // Two fields, because the second one has a job beyond politeness.
  //
  // One name was enough while a name was only ever shown. It stopped being
  // enough the moment two of them had to be told apart: "Hari" against an
  // address book holding two Haris has nothing to choose with. The first
  // name is what gets displayed; the full name is what makes "Hari Prasad"
  // decisive. See `core/person_names.py` on the server.
  const [firstName, setFirstName] = useState('');
  const [lastName, setLastName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmation, setConfirmation] = useState('');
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

    // Said before the request rather than after: a round trip to be told the
    // password is short is a round trip that did not need to happen. The
    // rules are shared with the web app and with the server's `Password`
    // constraint rather than restated here.
    if (!passwordsReady(password, confirmation)) return;

    setBusy(true);
    try {
      await signUp({
        email: email.trim(),
        password,
        firstName: firstName.trim(),
        lastName: lastName.trim(),
        preferredLanguage: language,
      });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not create the account.');
    } finally {
      setBusy(false);
    }
  }

  const passwordIssue = passwordProblem(password);
  const confirmationIssue = confirmationProblem(password, confirmation);
  const ready =
    firstName.trim().length > 0 &&
    // Required, and the server requires it too when both halves are sent.
    // Asking for a surname and then accepting a blank one would collect the
    // field without getting the thing it is for.
    lastName.trim().length > 0 &&
    email.trim().length > 0 &&
    passwordsReady(password, confirmation);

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
        label="First name"
        value={firstName}
        onChangeText={setFirstName}
        placeholder="What people call you"
        autoCapitalize="words"
        autoComplete="given-name"
        returnKeyType="next"
        onSubmitEditing={() => lastNameRef.current?.focus()}
        submitBehavior="submit"
      />

      <Field
        ref={lastNameRef}
        label="Last name"
        value={lastName}
        onChangeText={setLastName}
        // Says what it is for, because "why do you need my surname" is the
        // fair question and the answer is a good one: it is what stops a
        // task meant for one Hari landing on another.
        placeholder="So two people with your first name can be told apart"
        autoCapitalize="words"
        autoComplete="family-name"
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
        returnKeyType="next"
        onSubmitEditing={() => confirmRef.current?.focus()}
        submitBehavior="submit"
        hint="Length beats punctuation. A short phrase you will remember is fine."
        // The client-side rule first, then whatever the server said — this
        // field is where a failed registration has always reported itself,
        // and leaving only `passwordIssue` here would make a rejected email
        // silent.
        error={passwordIssue ?? error}
      />

      <Field
        ref={confirmRef}
        label="Confirm password"
        value={confirmation}
        onChangeText={setConfirmation}
        placeholder="Type it again"
        autoCapitalize="none"
        // `new-password` on both, so the keychain offers to generate once and
        // fills the pair rather than storing this as a second credential.
        autoComplete="new-password"
        secureTextEntry
        returnKeyType="go"
        onSubmitEditing={() => void submit()}
        error={confirmationIssue}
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
