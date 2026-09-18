'use client';

import { useId, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes } from 'react';

const CONTROL_CLASSES =
  'h-11 w-full rounded-lg border border-rule bg-surface px-3.5 text-[15px] text-ink ' +
  'transition-[border-color,box-shadow] duration-150 ease-out ' +
  'placeholder:text-ink-soft/70 ' +
  'hover:border-ink-soft/50 ' +
  'focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25 ' +
  'aria-[invalid=true]:border-danger aria-[invalid=true]:ring-danger/20';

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

export function Field({ label, hint, error, className = '', ...props }: FieldProps) {
  const id = useId();
  return (
    <FieldShell label={label} hint={hint} error={error} controlId={id}>
      <input
        id={id}
        aria-invalid={Boolean(error)}
        aria-describedby={`${id}-message`}
        className={`${CONTROL_CLASSES} ${className}`}
        {...props}
      />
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
