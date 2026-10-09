'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useState, type FormEvent } from 'react';

import {
  PASSWORD_MIN_LENGTH,
  confirmationProblem,
  passwordProblem,
  passwordsReady,
} from '@toktok/contracts';

import { Button } from '@/components/ui/button';
import { Field } from '@/components/ui/field';
import { LanguageSelect } from '@/components/ui/language-select';
import { useAuth } from '@/lib/auth';

/**
 * What someone may choose for themselves when signing up.
 *
 * Admin is absent — deliberately, and not only from this list. The server
 * rejects a privileged role on /v1/auth/register whatever the form sends, so
 * removing it here is the courtesy and the schema is the control. The first
 * administrator is made by `npm run admin:grant`; every one after that by an
 * existing admin.
 */
const EMPLOYEE_ROLES = [
  { value: 'employee', label: 'Employee' },
  { value: 'developer', label: 'Developer' },
  { value: 'hr', label: 'HR' },
  { value: 'manager', label: 'Manager' },
] as const;

export default function SignUpPage() {
  const { signUp, status } = useAuth();
  const router = useRouter();

  const [displayName, setDisplayName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmation, setConfirmation] = useState('');
  const [phone, setPhone] = useState('');
  const [role, setRole] = useState<string>('employee');
  const [department, setDepartment] = useState('');
  const [language, setLanguage] = useState('en-IN');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (status === 'authenticated') router.replace('/chat');
  }, [status, router]);

  // Mirrors the server's rule so the person is told before they submit, not
  // after. The server still enforces it — this is courtesy, not security.
  // Shared with the mobile app rather than restated: both used to declare
  // their own `10` and neither knew the server also caps at 128.
  const passwordIssue = passwordProblem(password);
  const confirmationIssue = confirmationProblem(password, confirmation);
  const canSubmit = passwordsReady(password, confirmation);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    // Belt as well as braces: the button is disabled, and a form can still
    // be submitted with Enter from a focused field.
    if (!canSubmit) return;
    setError(null);
    setSubmitting(true);
    try {
      await signUp({
        email,
        password,
        displayName,
        preferredLanguage: language,
        phone: phone.trim() || null,
        role,
        department: department.trim() || null,
      });
      router.replace('/chat');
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
          error={passwordIssue ?? undefined}
          required
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <Field
          label="Confirm password"
          type="password"
          name="confirm-password"
          // `new-password` on both, so a manager offers to generate once and
          // fills the pair rather than treating this as a second credential.
          autoComplete="new-password"
          placeholder="Type it again"
          error={confirmationIssue ?? undefined}
          required
          value={confirmation}
          onChange={(event) => setConfirmation(event.target.value)}
        />
        <Field
          label="Mobile number"
          type="tel"
          name="phone"
          autoComplete="tel"
          placeholder="+91 98765 43210"
          hint="Optional. Helps colleagues find you, and helps voice routing reach the right person."
          value={phone}
          onChange={(event) => setPhone(event.target.value)}
        />

        <label className="mb-3 flex flex-col gap-1.5 text-[13px] font-medium text-ink">
          Role
          <select
            name="role"
            value={role}
            onChange={(event) => setRole(event.target.value)}
            className="rounded-lg border border-rule bg-ground px-3 py-2 text-[14px] font-normal text-ink transition-colors focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
          >
            {EMPLOYEE_ROLES.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
          <span className="text-[12.5px] font-normal text-ink-soft">
            An administrator can change this later.
          </span>
        </label>

        <Field
          label="Department or team"
          name="department"
          autoComplete="organization-title"
          placeholder="Engineering"
          hint="Optional. Used for search and for the groups you are added to."
          value={department}
          onChange={(event) => setDepartment(event.target.value)}
        />

        <LanguageSelect
          label="Language"
          hint="Used for voice messages and for reading documents back to you."
          value={language}
          onChange={setLanguage}
        />

        {error && (
          <div
            role="alert"
            className="mb-3 rounded-lg border border-danger bg-danger-wash px-3.5 py-2.5 text-[13.5px] text-danger"
          >
            {error}
          </div>
        )}

        {/* `noValidate` on the form means the `required` attributes do not
            stop a submit, so the gate is here and in `handleSubmit`. */}
        <Button
          type="submit"
          loading={submitting}
          disabled={!canSubmit}
          className="w-full"
        >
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
