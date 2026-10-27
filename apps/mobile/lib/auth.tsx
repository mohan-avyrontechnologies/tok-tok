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
import type { components } from '@toktok/api-client';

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
import * as shade from './shade';
import {
  clearStoredSession,
  getRefreshToken,
  getStoredUser,
  openSessionGate,
  setAccessToken,
  setTokenRefresher,
  statusAtLaunch,
  setRefreshToken,
  setStoredUser,
} from './session';

/**
 * The signed-in person, as the API describes them.
 *
 * Generated rather than written out here. The hand-written version drifted
 * the moment the server grew a preference — `announce_enabled` and
 * `announce_categories` were on the wire and invisible to every screen,
 * which is the quiet half of a duplicated type and is part of why no
 * notification preference had ever been surfaced on either platform.
 */
export type CurrentUser = components['schemas']['OwnProfile'];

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
    /**
     * Both halves, separately.
     *
     * The first name is what gets displayed; the full name is what tells two
     * people with that first name apart. Sending both is also what marks the
     * account as not needing the one-time "is this right?" prompt — see
     * `names_confirmed_at`.
     */
    firstName: string;
    lastName: string;
    preferredLanguage: string;
  }) => Promise<void>;
  signOut: () => Promise<void>;
  updateUser: (patch: Partial<CurrentUser>) => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

/** Renew before the token actually dies, so no request races expiry. */
const REFRESH_MARGIN_SECONDS = 60;

/**
 * How long a launch will wait for the session gate before letting requests
 * through regardless.
 *
 * Twenty seconds is chosen against a cold start, not a warm request. A
 * free-tier instance that has gone to sleep takes most of that to answer its
 * first call, and cutting it short would turn a slow launch into a screenful
 * of errors — so this is a backstop for a request that has genuinely
 * stopped, not a timeout for one that is slow.
 */
const LAUNCH_GATE_DEADLINE_MS = 20_000;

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
      setAccessToken(session.access_token, session.expires_in);
      // Refresh tokens rotate: each refresh returns a new one and retires the
      // old. Persisting it is what makes the next cold start silent.
      if (session.refresh_token) await setRefreshToken(session.refresh_token);
      setUser(session.user);
      setStatus('authenticated');
      // Kept so the next launch can paint a real chat list — with the right
      // name on it and own-messages on the right side — before the server
      // has said a word. Not awaited: nothing downstream needs it to have
      // landed, and the chat list should not wait on a keychain write.
      void setStoredUser(session.user);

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
        // Whatever the answer was, requests are no longer waiting on one.
        // In the `finally` rather than on the success path: a refresh that
        // failed must release them to fail honestly, not hang forever.
        openSessionGate();
      }
    })();

    inFlight.current = attempt;
    return attempt;
  }, [applySession, clearSession]);

  refreshRef.current = refresh;

  // Let `getAccessToken` renew a token that aged out while the device slept.
  //
  // The timer above handles a phone somebody is holding. This handles the one
  // that was face-down for twenty minutes, where no timer ran at all and the
  // first thing to happen on waking is a request carrying a dead token.
  //
  // Registered through a ref so the identity handed over never changes: the
  // effect runs once, and `refreshRef.current` is whatever the latest render
  // produced.
  useEffect(() => {
    setTokenRefresher(() => refreshRef.current());
    return () => setTokenRefresher(null);
  }, []);

  // Restore on launch, without making anybody watch it happen.
  //
  // The keychain already knows whether this person was signed in, and it
  // answers in milliseconds. So: read it, decide, paint. The refresh happens
  // behind that, and requests wait on the gate rather than the whole app
  // waiting on them.
  //
  // This has now been got wrong twice, in the same direction both times, so
  // it is worth being blunt about the rule: **nothing on screen may wait on
  // the network at launch.** First it was `await refresh()` with the splash
  // held until it answered. Then it was a `setStatus` that only ran when a
  // cached profile happened to exist — which looks like a smaller mistake
  // and is the same one, because a token with no snapshot went back to
  // waiting on the network with the splash still up.
  //
  // The cost is a session whose refresh token has expired — thirty days
  // untouched — which shows the app for a moment before returning to
  // sign-in. That is the rare case, and the right one to make slower.
  useEffect(() => {
    // Nothing may queue on the gate for ever either.
    //
    // `refresh()` opens it in a `finally`, which is the right place — but a
    // `finally` never runs if the request never settles, and no fetch in
    // this app sets a deadline. A sleeping instance can hold a connection
    // open for the length of its cold start, and every authenticated request
    // made in that window waits behind it: the app paints, and then every
    // screen on it spins.
    //
    // Generous on purpose. An ordinary cold start is slow and legitimate,
    // and this must not pre-empt a refresh that is merely taking its time.
    // When it does fire, requests go out with whatever token there is and
    // fail in a way somebody can see and retry — which beats a spinner with
    // no end.
    const gateDeadline = setTimeout(openSessionGate, LAUNCH_GATE_DEADLINE_MS);

    void (async () => {
      const [stored, snapshot] = await Promise.all([
        getRefreshToken(),
        getStoredUser<CurrentUser>(),
      ]);

      if (!stored) {
        // Nothing to restore, and nothing to ask the server. Straight to
        // sign-in with no network call at all.
        setUser(null);
        setStatus('anonymous');
        openSessionGate();
        return;
      }

      // Believed, provisionally. The refresh below is what confirms it, and
      // `clearSession` is what undoes it if the token is dead.
      //
      // The status comes from the token, not from the snapshot. That
      // distinction is the whole of the bug this once had: `setStatus` used
      // to sit inside the `if` below, so a token with no cached profile left
      // the launch on `loading` and waiting for `refresh()` — and the
      // navigator holds the splash screen for exactly that state. On a
      // free-tier instance asleep for fifteen minutes that wait is a cold
      // start long, with nothing on screen to say so. Clearing the app's data
      // appeared to fix it only because a launch with no token never makes
      // the call at all.
      if (snapshot) setUser(snapshot);
      setStatus(statusAtLaunch(true));

      // Not awaited, for the same reason the status no longer depends on it:
      // nothing on screen may wait on a request that has no deadline. It
      // still runs, it still corrects the status to anonymous if the token is
      // dead, and requests still queue on the gate until it answers.
      void refresh();
    })();

    return () => {
      clearTimeout(gateDeadline);
      clearTimer();
    };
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
    async ({ email, password, firstName, lastName, preferredLanguage }) => {
      const result = await api
        .POST('/v1/auth/register', {
          body: {
            email,
            password,
            first_name: firstName,
            last_name: lastName,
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
      // And the notifications already delivered, which is the half with
      // their messages in it: a line in the shade naming a sender and
      // quoting what they said outlives the session it belongs to.
      await shade.clearEverything();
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
