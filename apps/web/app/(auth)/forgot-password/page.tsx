'use client';

/**
 * Asking for a reset link.
 *
 * Unauthenticated, because being locked out is the whole reason anybody is
 * here. Until now this page did not exist and the sign-in screen said "ask an
 * administrator" — honest at the time, since there was no mail transport in the
 * product at all.
 *
 * ## Why the success message is deliberately vague
 *
 * It says "if that address has an account" rather than "sent". The server
 * answers 202 whether or not the address is one we know, because an endpoint
 * that distinguished them would be a membership oracle: feed it a list and
 * learn which addresses belong to real people here, which is the opening move
 * of a credential-stuffing run and of a targeted phishing message.
 *
 * So this page must not improve on that. A friendlier "check your inbox!" would
 * reintroduce exactly the leak the server closed, by implying a mail exists.
 * The vagueness is the feature, and it is worth the small cost of a person
 * briefly wondering whether they typed the right address.
 */

import Link from 'next/link';
import { useState, type CSSProperties, type FormEvent } from 'react';

import { Button } from '@/components/ui/button';
import { Field } from '@/components/ui/field';
import { api, errorMessage } from '@/lib/api';

const reveal = (ms: number) => ({ '--tt-reveal-delay': `${ms}ms` }) as CSSProperties;

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [asked, setAsked] = useState(false);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const { error: failed } = await api.POST('/v1/auth/password/forgot', {
        body: { email: email.trim() },
      });
      if (failed) {
        // A 502 means the relay is broken, which is worth saying: somebody
        // waiting on a mail that was never going to come is worse off than
        // somebody told it failed. A 422 means the address is malformed.
        setError(errorMessage(failed, 'Could not send that. Try again shortly.'));
        return;
      }
      setAsked(true);
    } finally {
      setSubmitting(false);
    }
  }

  if (asked) {
    return (
      <div className="flex flex-col gap-6">
        <div className="tt-reveal flex flex-col gap-2" style={reveal(80)}>
          <h1 className="text-[22px] font-semibold text-ink">Check your email</h1>
          <p className="text-[14px] leading-relaxed text-ink-mid">
            If <span className="font-medium text-ink">{email.trim()}</span> has a Tok-Tok
            account, a link to choose a new password is on its way. It works once and
            expires in 24 hours.
          </p>
          <p className="text-[13px] leading-relaxed text-ink-soft">
            Nothing arrived? Check the address above, and your spam folder.
          </p>
        </div>

        <Link
          href="/sign-in"
          className="tt-reveal text-center text-[14px] font-semibold text-accent-ink underline-offset-4 transition-opacity hover:underline hover:opacity-80"
          style={reveal(200)}
        >
          Back to sign in
        </Link>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="tt-reveal flex flex-col gap-2" style={reveal(80)}>
        <h1 className="text-[22px] font-semibold text-ink">Reset your password</h1>
        <p className="text-[14px] leading-relaxed text-ink-mid">
          Tell us the address you signed up with and we will send you a link.
        </p>
      </div>

      <form onSubmit={handleSubmit} noValidate>
        <div className="flex flex-col gap-4">
          <Field
            label="Email"
            type="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            autoComplete="email"
            required
            style={reveal(160)}
          />

          {error && (
            <p
              role="alert"
              className="rounded-lg border border-danger bg-danger-wash px-3 py-2 text-[13px] text-danger"
            >
              {error}
            </p>
          )}

          <Button
            type="submit"
            loading={submitting}
            className="w-full hover:-translate-y-px"
            style={reveal(240)}
          >
            {submitting ? 'Sending' : 'Send me a link'}
          </Button>
        </div>
      </form>

      <p className="tt-reveal text-center text-[14px] text-ink-mid" style={reveal(320)}>
        Remembered it?{' '}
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
