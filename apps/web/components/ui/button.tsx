'use client';

import type { ButtonHTMLAttributes, ReactNode } from 'react';

type Variant = 'primary' | 'secondary' | 'ghost';

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  loading?: boolean;
  children: ReactNode;
}

const VARIANTS: Record<Variant, string> = {
  primary:
    'bg-accent text-white hover:brightness-110 active:brightness-95 ' +
    'shadow-[0_1px_2px_rgba(13,27,30,0.12),0_8px_20px_-12px_rgba(176,87,12,0.5)]',
  secondary: 'bg-surface text-ink border border-rule hover:border-accent',
  ghost: 'text-ink-soft hover:text-ink hover:bg-surface-raised',
};

export function Button({
  variant = 'primary',
  loading = false,
  disabled,
  className = '',
  children,
  ...props
}: ButtonProps) {
  return (
    <button
      // A loading button stays enabled to screen readers via aria-busy but
      // cannot be pressed twice — double-submitting a sign-up would be a
      // confusing 409.
      disabled={disabled || loading}
      aria-busy={loading}
      className={
        'relative inline-flex h-11 items-center justify-center gap-2 rounded-lg px-5 ' +
        'text-sm font-semibold tracking-tight transition-[transform,filter,border-color,background-color] ' +
        'duration-150 ease-out active:translate-y-px ' +
        'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent ' +
        'disabled:cursor-not-allowed disabled:opacity-60 disabled:active:translate-y-0 ' +
        `${VARIANTS[variant]} ${className}`
      }
      {...props}
    >
      {loading && (
        <span
          aria-hidden
          className="size-4 animate-spin rounded-full border-2 border-current border-t-transparent opacity-80"
        />
      )}
      {children}
    </button>
  );
}
