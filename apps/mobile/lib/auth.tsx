/**
 * The session, for a device.
 *
 * Structurally the same as the web provider — single-flight refresh, a timer
 * that renews before expiry, silent restore on launch — because the failure
 * modes it guards against are not browser-specific. Two differences are:
 *
 *   - The refresh token is read from and written to the keychain, and sent in
 *     the request body. Web omits it and the server reads its cookie.
 *   - Restoring on launch is a real async read, so there is a genuine
 *     `loading` state the navigator must not render past. A phone showing the
 *     sign-in screen for one frame before snapping to the chat list is the
 *     tell of an app that got this wrong.
 */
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
import { AppState } from 'react-native';

import * as alarms from './alarms';
import { api, errorMessage, UNREACHABLE } from './api';
import { CLIENT_PLATFORM } from './config';
import * as push from './push';
import { clearStoredSession, getRefreshToken, setAccessToken, setRefreshToken } from './session';

export interface CurrentUser {
  id: string;
  email: string | null;
  display_name: string;
  avatar_url: string | null;
  preferred_language: string;
  platform_role: string;
}

export type AuthStatus = 'loading' | 'authenticated' | 'anonymous';

interface AuthSession {
  access_token: string;
  refresh_token?: string | null;
  expires_in: number;
  user: CurrentUser;
}

interface AuthContextValue {
  user: CurrentUser | null;
  status: AuthStatus;
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (input: {
    email: string;
    password: string;
    displayName: string;
    preferredLanguage: string;
  }) => Promise<void>;
  signOut: () => Promise<void>;
  updateUser: (patch: Partial<CurrentUser>) => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

/** Renew before the token actually dies, so no request races expiry. */
const REFRESH_MARGIN_SECONDS = 60;

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [status, setStatus] = useState<AuthStatus>('loading');
  const refreshTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const inFlight = useRef<Promise<boolean> | null>(null);
  // Read by the AppState listener, which must not capture a stale status.
  const statusRef = useRef<AuthStatus>('loading');
  statusRef.current = status;

  const clearTimer = useCallback(() => {
    if (refreshTimer.current) {
      clearTimeout(refreshTimer.current);
      refreshTimer.current = null;
    }
  }, []);

  const refreshRef = useRef<() => Promise<boolean>>(async () => false);

  const applySession = useCallback(
    async (session: AuthSession) => {
      setAccessToken(session.access_token);
      // Refresh tokens rotate: each refresh returns a new one and retires the
      // old. Persisting it is what makes the next cold start silent.
      if (session.refresh_token) await setRefreshToken(session.refresh_token);
      setUser(session.user);
      setStatus('authenticated');

      // Claim this device's Firebase token for whoever just signed in. Not
      // awaited: it talks to Google and then to our own API, and the chat
      // list must not wait on either. Every failure inside is swallowed —
      // the app works without push, it just works more quietly.
      void push.register();

      clearTimer();
      const delay = Math.max(session.expires_in - REFRESH_MARGIN_SECONDS, 30) * 1000;
      refreshTimer.current = setTimeout(() => void refreshRef.current(), delay);
    },
    [clearTimer],
  );

  const clearSession = useCallback(async () => {
    clearTimer();
    await clearStoredSession();
    setUser(null);
    setStatus('anonymous');
  }, [clearTimer]);

  const refresh = useCallback(async (): Promise<boolean> => {
    // Single-flight, for the same reason as on web: refresh tokens are
    // single-use, so two concurrent calls send the same token twice — the
    // first spends it and the second looks like a replay. Sharing one
    // in-flight promise means there is only ever one token in play.
    if (inFlight.current) return inFlight.current;

    const attempt = (async () => {
      try {
        const stored = await getRefreshToken();
        if (!stored) {
          await clearSession();
          return false;
        }

        const { data, error } = await api.POST('/v1/auth/refresh', {
          body: { refresh_token: stored, platform: CLIENT_PLATFORM },
        });
        if (error || !data) {
          await clearSession();
          return false;
        }
        await applySession(data as unknown as AuthSession);
        return true;
      } catch {
        // fetch rejects outright when the API is unreachable. Render
        // signed-out rather than throwing an unhandled rejection on launch.
        await clearSession();
        return false;
      } finally {
        inFlight.current = null;
      }
    })();

    inFlight.current = attempt;
    return attempt;
  }, [applySession, clearSession]);

  refreshRef.current = refresh;

  // Restore on launch: the keychain may hold a token from a previous run.
  useEffect(() => {
    void refresh();
    return clearTimer;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // A phone spends most of its life asleep, and timers do not fire reliably
  // while it is. Coming back to the foreground is the moment to check the
  // token is still good, rather than letting the first tap fail.
  useEffect(() => {
    const subscription = AppState.addEventListener('change', (next) => {
      if (next === 'active' && statusRef.current === 'authenticated') {
        void refresh();
      }
    });
    return () => subscription.remove();
  }, [refresh]);

  const signIn = useCallback<AuthContextValue['signIn']>(
    async (email, password) => {
      const result = await api
        .POST('/v1/auth/login', { body: { email, password, platform: CLIENT_PLATFORM } })
        .catch(() => null);
      if (!result) throw new Error(UNREACHABLE);
      if (result.error || !result.data) {
        throw new Error(errorMessage(result.error, 'Could not sign in.'));
      }
      await applySession(result.data as unknown as AuthSession);
    },
    [applySession],
  );

  const signUp = useCallback<AuthContextValue['signUp']>(
    async ({ email, password, displayName, preferredLanguage }) => {
      const result = await api
        .POST('/v1/auth/register', {
          body: {
            email,
            password,
            display_name: displayName,
            preferred_language: preferredLanguage,
            platform: CLIENT_PLATFORM,
          },
        })
        .catch(() => null);
      if (!result) throw new Error(UNREACHABLE);
      if (result.error || !result.data) {
        throw new Error(errorMessage(result.error, 'Could not create the account.'));
      }
      await applySession(result.data as unknown as AuthSession);
    },
    [applySession],
  );

  const signOut = useCallback(async () => {
    // Clear locally whatever the server says. The user asked to be signed
    // out; a failed request must not leave them looking signed in.
    try {
      // Before the session is cleared, not after: handing the push token back
      // is an authenticated request, and the access token it needs is one of
      // the things `clearSession` throws away. Getting this order wrong leaves
      // the server still sending this person's notifications to a phone they
      // have signed out of, and nothing about it looks broken from here.
      await push.unregister();

      const stored = await getRefreshToken();
      await api.POST('/v1/auth/logout', {
        body: { refresh_token: stored, all_sessions: false },
      });
    } catch {
      // Intentionally ignored — see above.
    } finally {
      await clearSession();
      // The alarms belong to the person leaving. Left behind, the phone
      // would ring at eleven for a meeting the next person to sign in knows
      // nothing about — and the notification would name it.
      await alarms.clear();
    }
  }, [clearSession]);

  const updateUser = useCallback((patch: Partial<CurrentUser>) => {
    setUser((current) => (current ? { ...current, ...patch } : current));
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
