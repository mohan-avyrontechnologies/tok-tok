'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useState, type CSSProperties, type FormEvent } from 'react';

import { Button } from '@/components/ui/button';
import { Field } from '@/components/ui/field';
import { useAuth } from '@/lib/auth';

/** Each element trails the one above it, so the form assembles in reading
 *  order instead of appearing all at once. */
const reveal = (ms: number) => ({ '--tt-reveal-delay': `${ms}ms` }) as CSSProperties;

export default function SignInPage() {
  const { signIn, status } = useAuth();
  const router = useRouter();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // Someone with a live session should not be looking at a sign-in form.
  useEffect(() => {
    if (status === 'authenticated') router.replace('/chat');
  }, [status, router]);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await signIn(email, password);
      router.replace('/chat');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not sign in.');
      setSubmitting(false);
    }
  }

  return (
    <div className="flex flex-col gap-7">
      <header className="tt-reveal flex flex-col gap-2" style={reveal(80)}>
        <h1 className="text-[28px] font-bold tracking-tight text-ink">Welcome back</h1>
        <p className="text-[15px] text-ink-mid">Sign in to pick up your conversations.</p>
      </header>

      <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-1">
        <div className="tt-reveal" style={reveal(180)}>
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
        </div>
        <div className="tt-reveal" style={reveal(250)}>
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
        </div>

        {error && (
          <div
            role="alert"
            className="tt-reveal mb-3 rounded-lg border border-danger bg-danger-wash px-3.5 py-2.5 text-[13.5px] text-danger"
          >
            {error}
          </div>
        )}

        <div className="tt-reveal" style={reveal(320)}>
          <Button
            type="submit"
            loading={submitting}
            className="w-full hover:-translate-y-px"
          >
            {submitting ? 'Signing in' : 'Sign in'}
          </Button>
        </div>
      </form>

      {/* This said "ask an administrator" for three phases, which was honest:
          there was no mail transport in the product and a form promising a link
          would have been a lie. There is one now. */}
      <p className="tt-reveal text-center text-[13px] text-ink-soft" style={reveal(380)}>
        <Link
          href="/forgot-password"
          className="underline-offset-4 transition-opacity hover:underline hover:opacity-80"
        >
          Forgotten your password?
        </Link>
      </p>

      <p className="tt-reveal text-center text-[14px] text-ink-mid" style={reveal(440)}>
        New to Tok-Tok?{' '}
        <Link
          href="/sign-up"
          className="font-semibold text-accent-ink underline-offset-4 transition-opacity hover:underline hover:opacity-80"
        >
          Create an account
        </Link>
      </p>
    </div>
  );
}
