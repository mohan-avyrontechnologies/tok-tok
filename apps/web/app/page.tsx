'use client';

import { useRouter } from 'next/navigation';
import { useEffect } from 'react';

import { useAuth } from '@/lib/auth';

/**
 * The entry point just decides where you belong.
 *
 * P2 replaces this with the conversation list, which is what a signed-in
 * person should actually land on.
 */
export default function HomePage() {
  const { status } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (status === 'authenticated') router.replace('/profile');
    if (status === 'anonymous') router.replace('/sign-in');
  }, [status, router]);

  return (
    <div className="flex min-h-dvh items-center justify-center" aria-busy="true">
      <span className="sr-only">Loading Tok-Tok</span>
      <div
        aria-hidden
        className="size-6 animate-spin rounded-full border-2 border-rule border-t-accent"
      />
    </div>
  );
}
