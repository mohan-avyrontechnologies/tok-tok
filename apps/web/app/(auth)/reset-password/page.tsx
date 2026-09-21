'use client';

/**
 * Choosing a new password from a link an administrator sent.
 *
 * Unauthenticated, because being locked out is the whole reason anyone is
 * here. The token in the query string *is* the credential — there is nothing
 * else to prove, and nothing on this page identifies whose account it is.
 * That is deliberate: a link that leaked would otherwise also leak an email
 * address.
 *
 * Every failure reads the same, because the server answers the same way to a
 * spent link, an expired one and one that was never real. Telling them apart
 * would let somebody map which links had once existed.
 */

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { Suspense, useState, type CSSProperties, type FormEvent } from 'react';

import { Button } from '@/components/ui/button';
import { Field } from '@/components/ui/field';
import { api, errorMessage } from '@/lib/api';

const reveal = (ms: number) => ({ '--tt-reveal-delay': `${ms}ms` }) as CSSProperties;

const MIN_LENGTH = 8;

function ResetPasswordForm() {
  const router = useRouter();
  const token = useSearchParams().get('token') ?? '';

  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [done, setDone] = useState(false);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    // Checked here as well as on the server, because a typo in a password
    // you cannot see is worth catching before it becomes the password.
    if (password !== confirm) {
      setError('Those two do not match.');
      return;
    }
    setError(null);
    setSubmitting(true);

    const result = await api.POST('/v1/auth/password/reset', { body: { token, password } });
    if (result.error) {
      setError(errorMessage(result.error, 'Could not set that password.'));
      setSubmitting(false);
      return;
    }

    // Not signed in automatically. The reset ended every session this
    // account had, and typing the new password once is how somebody finds
    // out whether they will remember it.
    setDone(true);
    setTimeout(() => router.replace('/sign-in'), 2500);
  }

  if (!token) {
    return (
      <div className="flex flex-col gap-4">
        <h1 className="text-[28px] font-bold tracking-tight text-ink">Something is missing</h1>
        <p className="text-[15px] text-ink-mid">
          This page needs the link an administrator sent you, in full. Open it again from the
          message rather than typing the address.
        </p>
        <Link
          href="/sign-in"
          className="text-[14px] font-semibold text-accent-ink underline-offset-4 hover:underline"
        >
          Back to sign in
        </Link>
      </div>
    );
  }

  if (done) {
    return (
      <div className="flex flex-col gap-4">
        <h1 className="text-[28px] font-bold tracking-tight text-ink">That is set</h1>
        <p className="text-[15px] text-ink-mid">
          Sign in with your new password. Every device that was signed in before has been signed
          out.
        </p>
        <Link
          href="/sign-in"
          className="text-[14px] font-semibold text-accent-ink underline-offset-4 hover:underline"
        >
          Go to sign in
        </Link>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-7">
      <header className="tt-reveal flex flex-col gap-2" style={reveal(80)}>
        <h1 className="text-[28px] font-bold tracking-tight text-ink">Choose a password</h1>
        <p className="text-[15px] text-ink-mid">
          This link works once. Nobody else sees what you pick here.
        </p>
      </header>

      <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-1">
        <div className="tt-reveal" style={reveal(180)}>
          <Field
            label="New password"
            type="password"
            name="new-password"
            autoComplete="new-password"
            placeholder={`At least ${MIN_LENGTH} characters`}
            required
            minLength={MIN_LENGTH}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </div>
        <div className="tt-reveal" style={reveal(250)}>
          <Field
            label="Type it again"
            type="password"
            name="confirm-password"
            autoComplete="new-password"
            placeholder="The same password"
            required
            value={confirm}
            onChange={(event) => setConfirm(event.target.value)}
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
            disabled={password.length < MIN_LENGTH}
            className="w-full hover:-translate-y-px"
          >
            {submitting ? 'Setting it' : 'Set password'}
          </Button>
        </div>
      </form>

      <p className="tt-reveal text-center text-[14px] text-ink-mid" style={reveal(400)}>
        Remembered it after all?{' '}
        <Link
          href="/sign-in"
          className="font-semibold text-accent-ink underline-offset-4 transition-opacity hover:underline hover:opacity-80"
        >
          Sign in
        </Link>
      </p>
    </div>
  );
}

export default function ResetPasswordPage() {
  // `useSearchParams` opts the subtree into client rendering, and Next needs
  // the boundary to be explicit or the whole route falls back to it.
  return (
    <Suspense fallback={null}>
      <ResetPasswordForm />
    </Suspense>
  );
}
