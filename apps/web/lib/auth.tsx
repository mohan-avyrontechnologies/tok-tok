'use client';

import type { components } from '@toktok/api-client';

import { useRouter } from 'next/navigation';
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';

import { api, errorMessage } from './api';
import { setAccessToken } from './session';

/**
 * The signed-in person, as the API describes them.
 *
 * Generated rather than written out here. The hand-written version drifted
 * the moment the server grew a preference — `announce_enabled` and
 * `announce_categories` were on the wire and invisible to every screen,
 * which is the quiet half of a duplicated type and is why none of the
 * notification preferences had ever been surfaced.
 *
 * `platform_role` on it decides whether the admin link is *shown*. It is
 * never what grants access: every admin request is checked again on the
 * server, so editing this in devtools reveals a link that leads to 404s.
 */
export type CurrentUser = components['schemas']['OwnProfile'];

/** True when the admin entry point should be offered. Not an authorisation. */
export function isAdmin(user: CurrentUser | null): boolean {
  return user?.platform_role === 'admin' || user?.platform_role === 'super_admin';
}

type Status = 'loading' | 'authenticated' | 'anonymous';

interface AuthContextValue {
  user: CurrentUser | null;
  status: Status;
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (input: {
    email: string;
    password: string;
    displayName: string;
    preferredLanguage: string;
    phone?: string | null;
    role?: string | null;
    department?: string | null;
  }) => Promise<void>;
  signOut: () => Promise<void>;
  updateUser: (patch: Partial<CurrentUser>) => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

/** Refresh a little before the token actually dies, so no request races expiry. */
const REFRESH_MARGIN_SECONDS = 60;

/** Shown when fetch rejects outright, so the message names a cause worth checking. */
const UNREACHABLE = 'Cannot reach Tok-Tok. Check your connection and try again.';

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [status, setStatus] = useState<Status>('loading');
  const refreshTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const inFlight = useRef<Promise<boolean> | null>(null);

  const clearTimer = useCallback(() => {
    if (refreshTimer.current) {
      clearTimeout(refreshTimer.current);
      refreshTimer.current = null;
    }
  }, []);

  const applySession = useCallback(
    (session: { access_token: string; expires_in: number; user: CurrentUser }) => {
      setAccessToken(session.access_token);
      setUser(session.user);
      setStatus('authenticated');

      // Schedule the next silent refresh. Without this an idle tab would
      // start failing requests the moment the token expired.
      clearTimer();
      const delay = Math.max(session.expires_in - REFRESH_MARGIN_SECONDS, 30) * 1000;
      refreshTimer.current = setTimeout(() => void refresh(), delay);
    },
    [clearTimer],
  );

  const clearSession = useCallback(() => {
    clearTimer();
    setAccessToken(null);
    setUser(null);
    setStatus('anonymous');
  }, [clearTimer]);

  const refresh = useCallback(async (): Promise<boolean> => {
    // Single-flight. Refresh tokens rotate and are single-use, so two
    // concurrent calls would send the same token twice: the first spends it,
    // the second replays it, and the server cannot tell that apart from a
    // stolen token without help. Sharing one in-flight promise means there is
    // only ever one token in play.
    //
    // This is not hypothetical — React StrictMode double-invokes effects in
    // development, and restoring two tabs at once does the same in production.
    if (inFlight.current) return inFlight.current;

    const attempt = (async () => {
      try {
        // No refresh_token in the body: the browser sends the httpOnly cookie
        // and the server reads it there.
        const { data, error } = await api.POST('/v1/auth/refresh', {
          body: { platform: 'web' },
        });
        if (error || !data) {
          clearSession();
          return false;
        }
        applySession(data as never);
        return true;
      } catch {
        // fetch rejects outright when the API is unreachable or CORS blocks
        // the request — there is no response to inspect. Treat it the same as
        // a rejected session: the app renders signed-out rather than throwing
        // an unhandled rejection into the console on every load.
        clearSession();
        return false;
      } finally {
        inFlight.current = null;
      }
    })();

    inFlight.current = attempt;
    return attempt;
  }, [applySession, clearSession]);

  // On first load the page has no access token but may still hold a valid
  // refresh cookie from a previous visit. Try once, quietly.
  useEffect(() => {
    void refresh();
    return clearTimer;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const signIn = useCallback(
    async (email: string, password: string) => {
      const result = await api
        .POST('/v1/auth/login', { body: { email, password, platform: 'web' } })
        .catch(() => null);
      if (!result) throw new Error(UNREACHABLE);
      if (result.error || !result.data) {
        throw new Error(errorMessage(result.error, 'Could not sign in.'));
      }
      applySession(result.data as never);
    },
    [applySession],
  );

  const signUp = useCallback<AuthContextValue['signUp']>(
    async ({ email, password, displayName, preferredLanguage, phone, role, department }) => {
      const result = await api
        .POST('/v1/auth/register', {
          body: {
            email,
            password,
            display_name: displayName,
            phone: phone || null,
            // Employee roles only. The server refuses a privileged one
            // whatever this sends, which is what actually protects it.
            role: (role as never) || null,
            department: department || null,
            preferred_language: preferredLanguage,
            platform: 'web',
          },
        })
        .catch(() => null);
      if (!result) throw new Error(UNREACHABLE);
      if (result.error || !result.data) {
        throw new Error(errorMessage(result.error, 'Could not create the account.'));
      }
      applySession(result.data as never);
    },
    [applySession],
  );

  const signOut = useCallback(async () => {
    // Clear locally even if the request fails — the user asked to be signed
    // out, and the cookie expires on its own.
    try {
      await api.POST('/v1/auth/logout', { body: { all_sessions: false } });
    } finally {
      clearSession();
    }
  }, [clearSession]);

  const updateUser = useCallback((patch: Partial<CurrentUser>) => {
    setUser((current: CurrentUser | null) => (current ? { ...current, ...patch } : current));
  }, []);

  const value = useMemo(
    () => ({ user, status, signIn, signUp, signOut, updateUser }),
    [user, status, signIn, signUp, signOut, updateUser],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used inside AuthProvider.');
  return context;
}

/**
 * Send anonymous visitors to sign-in.
 *
 * Client-side because the session lives in memory; the server has no way to
 * know whether this tab is signed in. Real authorisation is enforced by the
 * API on every request — this only decides what to render.
 */
export function useRequireAuth(): { user: CurrentUser | null; status: Status } {
  const { user, status } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (status === 'anonymous') router.replace('/sign-in');
  }, [status, router]);

  return { user, status };
}
