'use client';

import {
  useId,
  useState,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
} from 'react';

const CONTROL_CLASSES =
  'h-11 w-full rounded-lg border border-rule bg-surface px-3.5 text-[15px] text-ink ' +
  'transition-[border-color,box-shadow] duration-150 ease-out ' +
  'placeholder:text-ink-soft/70 ' +
  'hover:border-ink-soft/50 ' +
  'focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25 ' +
  'aria-[invalid=true]:border-danger aria-[invalid=true]:ring-danger/20';

/**
 * An eye, open or struck through. Inline because the CSP forbids external
 * assets, and `currentColor` so it reads correctly in both themes.
 */
function Eye({ revealed }: { revealed: boolean }) {
  return (
    <svg
      viewBox="0 0 16 16"
      width="17"
      height="17"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.4"
      strokeLinecap="round"
      // The button already carries the label; the drawing is decoration.
      aria-hidden="true"
      focusable="false"
    >
      <path d="M1 8s2.5-4.5 7-4.5S15 8 15 8s-2.5 4.5-7 4.5S1 8 1 8Z" />
      <circle cx="8" cy="8" r="1.9" />
      {!revealed && <path d="M2.5 2.5l11 11" />}
    </svg>
  );
}

interface FieldShellProps {
  label: string;
  hint?: string;
  error?: string;
  controlId: string;
  children: ReactNode;
}

function FieldShell({ label, hint, error, controlId, children }: FieldShellProps) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={controlId} className="text-[13px] font-medium text-ink">
        {label}
      </label>
      {children}
      {/* aria-live so a validation message is announced, not just painted. */}
      <p
        id={`${controlId}-message`}
        aria-live="polite"
        className={`min-h-[1.05rem] text-[12.5px] ${error ? 'text-danger' : 'text-ink-soft'}`}
      >
        {error ?? hint ?? ''}
      </p>
    </div>
  );
}

interface FieldProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'id'> {
  label: string;
  hint?: string;
  error?: string;
}

export function Field({ label, hint, error, className = '', type, ...props }: FieldProps) {
  const id = useId();
  // Per field, deliberately. Revealing one password should not reveal the
  // one below it — on the change-password form those are two different
  // secrets, and on registration one of them is a confirmation whose whole
  // job is to be typed again rather than copied.
  const [revealed, setRevealed] = useState(false);

  const isPassword = type === 'password';
  const shown = isPassword && revealed;

  return (
    <FieldShell label={label} hint={hint} error={error} controlId={id}>
      <div className={isPassword ? 'relative' : undefined}>
        <input
          id={id}
          // Swapping the type is what reveals it. The alternative — a second
          // input holding the same value — gets saved by password managers
          // as a separate credential.
          type={shown ? 'text' : type}
          aria-invalid={Boolean(error)}
          aria-describedby={`${id}-message`}
          className={`${CONTROL_CLASSES} ${isPassword ? 'pr-11' : ''} ${className}`}
          {...props}
        />
        {isPassword && (
          <button
            // Not `submit`, which is what a button in a form defaults to.
            // Without this, revealing the password submits the form.
            type="button"
            onClick={() => setRevealed((value) => !value)}
            // The state is on the button rather than only in the icon, so a
            // screen reader announces the toggle instead of describing a
            // picture.
            aria-pressed={shown}
            aria-label={shown ? 'Hide password' : 'Show password'}
            aria-controls={id}
            className="absolute right-0 top-0 flex h-11 w-11 items-center justify-center rounded-r-lg text-ink-soft transition-colors hover:text-ink focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/25"
          >
            <Eye revealed={shown} />
          </button>
        )}
      </div>
    </FieldShell>
  );
}

interface SelectFieldProps extends Omit<SelectHTMLAttributes<HTMLSelectElement>, 'id'> {
  label: string;
  hint?: string;
  error?: string;
  // readonly so `as const` option lists pass without being copied.
  options: readonly { value: string; label: string }[];
}

export function SelectField({
  label,
  hint,
  error,
  options,
  className = '',
  ...props
}: SelectFieldProps) {
  const id = useId();
  return (
    <FieldShell label={label} hint={hint} error={error} controlId={id}>
      <select
        id={id}
        aria-invalid={Boolean(error)}
        aria-describedby={`${id}-message`}
        className={`${CONTROL_CLASSES} appearance-none bg-[length:16px] bg-[right_0.9rem_center] bg-no-repeat pr-10 ${className}`}
        style={{
          // Inline SVG chevron as a data URI — the CSP forbids external assets,
          // and currentColor keeps it correct in both themes.
          backgroundImage:
            "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16' fill='none' stroke='%235E7275' stroke-width='1.5'%3E%3Cpath d='M4 6l4 4 4-4'/%3E%3C/svg%3E\")",
        }}
        {...props}
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </FieldShell>
  );
}
