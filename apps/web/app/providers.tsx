'use client';

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useState, type ReactNode } from 'react';

import { AuthProvider } from '@/lib/auth';
import { I18nProvider } from '@/lib/i18n';
import { SocketProvider } from '@/lib/socket';

export function Providers({ children }: { children: ReactNode }) {
  // Created in state so each browser session gets one client and Fast Refresh
  // does not throw the cache away on every edit.
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 30_000,
            retry: 1,
            refetchOnWindowFocus: false,
          },
        },
      }),
  );

  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        {/* Inside AuthProvider: the reader's language comes from their
            profile, so i18n cannot resolve before the session does. */}
        <I18nProvider>
          <SocketProvider>{children}</SocketProvider>
        </I18nProvider>
      </AuthProvider>
    </QueryClientProvider>
  );
}
