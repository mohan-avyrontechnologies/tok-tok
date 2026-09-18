'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useState, type FormEvent } from 'react';

import { Button } from '@/components/ui/button';
import { Field } from '@/components/ui/field';
import { useAuth } from '@/lib/auth';

export default function SignInPage() {
  const { signIn, status } = useAuth();
  const router = useRouter();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // Someone with a live session should not be looking at a sign-in form.
  useEffect(() => {
    if (status === 'authenticated') router.replace('/profile');
  }, [status, router]);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await signIn(email, password);
      router.replace('/profile');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not sign in.');
      setSubmitting(false);
    }
  }

  return (
    <div className="flex flex-col gap-7">
      <header className="flex flex-col gap-2">
        <h1 className="text-[28px] font-bold tracking-tight text-ink">Welcome back</h1>
        <p className="text-[15px] text-ink-mid">Sign in to pick up your conversations.</p>
      </header>

      <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-1">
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
          autoComplete="current-password"
          placeholder="Your password"
          required
          value={password}
          onChange={(event) => setPassword(event.target.value)}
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
          {submitting ? 'Signing in' : 'Sign in'}
        </Button>
      </form>

      <p className="text-center text-[14px] text-ink-mid">
        New to Tok-Tok?{' '}
        <Link
          href="/sign-up"
          className="font-semibold text-accent-ink underline-offset-4 hover:underline"
        >
          Create an account
        </Link>
      </p>
    </div>
  );
}
