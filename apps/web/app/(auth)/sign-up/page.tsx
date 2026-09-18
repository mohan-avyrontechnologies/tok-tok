'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useState, type FormEvent } from 'react';

import { LANGUAGE_OPTIONS } from '@/lib/languages';
import { Button } from '@/components/ui/button';
import { Field, SelectField } from '@/components/ui/field';
import { useAuth } from '@/lib/auth';

const MIN_PASSWORD_LENGTH = 10;

export default function SignUpPage() {
  const { signUp, status } = useAuth();
  const router = useRouter();

  const [displayName, setDisplayName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [language, setLanguage] = useState('en-IN');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (status === 'authenticated') router.replace('/profile');
  }, [status, router]);

  // Mirrors the server's rule so the person is told before they submit, not
  // after. The server still enforces it — this is courtesy, not security.
  const passwordTooShort = password.length > 0 && password.length < MIN_PASSWORD_LENGTH;

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (passwordTooShort) return;
    setError(null);
    setSubmitting(true);
    try {
      await signUp({ email, password, displayName, preferredLanguage: language });
      router.replace('/profile');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not create the account.');
      setSubmitting(false);
    }
  }

  return (
    <div className="flex flex-col gap-7">
      <header className="flex flex-col gap-2">
        <h1 className="text-[28px] font-bold tracking-tight text-ink">Create your account</h1>
        <p className="text-[15px] text-ink-mid">Takes about a minute.</p>
      </header>

      <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-1">
        <Field
          label="Your name"
          name="displayName"
          autoComplete="name"
          placeholder="Abhilash"
          hint="How you appear to others — and what people will say out loud to reach you."
          required
          value={displayName}
          onChange={(event) => setDisplayName(event.target.value)}
        />
        <Field
          label="Email"
          type="email"
          name="email"
          autoComplete="email"
          placeholder="you@example.com"
          required
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <Field
          label="Password"
          type="password"
          name="password"
          autoComplete="new-password"
          placeholder="At least 10 characters"
          hint={`A memorable phrase beats a short password with symbols in it.`}
          error={passwordTooShort ? `Use at least ${MIN_PASSWORD_LENGTH} characters.` : undefined}
          required
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <SelectField
          label="Language"
          name="language"
          hint="Used for voice messages and for reading documents back to you."
          value={language}
          onChange={(event) => setLanguage(event.target.value)}
          options={LANGUAGE_OPTIONS}
        />

        {error && (
          <div
            role="alert"
            className="mb-3 rounded-lg border border-danger bg-danger-wash px-3.5 py-2.5 text-[13.5px] text-danger"
          >
            {error}
          </div>
        )}

        <Button type="submit" loading={submitting} className="w-full">
          {submitting ? 'Creating account' : 'Create account'}
        </Button>
      </form>

      <p className="text-center text-[14px] text-ink-mid">
        Already have an account?{' '}
        <Link
          href="/sign-in"
          className="font-semibold text-accent-ink underline-offset-4 hover:underline"
        >
          Sign in
        </Link>
      </p>
    </div>
  );
}
