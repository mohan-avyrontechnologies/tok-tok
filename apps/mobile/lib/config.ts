/**
 * Where the backend lives, from the app's point of view.
 *
 * There is one backend for web and mobile, so this file holds a URL and
 * nothing else — no second API surface, no mobile-only endpoints.
 *
 * The value arrives two ways, and both come from the same place. Metro
 * inlines `EXPO_PUBLIC_API_URL` into the bundle at build time; `app.config.ts`
 * copies it into `extra` so it is also visible to `expo config`, which is how
 * you check what a build is pointed at without unzipping the APK. Either is
 * authoritative — they cannot disagree.
 *
 * The fallback is `10.0.2.2`, the Android emulator's alias for the host
 * machine's loopback. `localhost` inside the emulator is the emulator itself,
 * so pointing there is the single most common way a first run fails with
 * nothing but a network error to explain it. That fallback is for `expo
 * start` only: `app.config.ts` refuses to build an installable APK against a
 * loopback address, because on a real phone it resolves to nothing.
 *
 * A physical device on the same Wi-Fi needs the host's LAN address, and the
 * backend has to be listening on it — `npm run api:lan`, not `api:dev`, which
 * binds 127.0.0.1 and is unreachable from anywhere else:
 *
 *     EXPO_PUBLIC_API_URL=http://192.168.1.108:8000 npx expo start
 */
import Constants from 'expo-constants';

interface Extra {
  apiUrl?: string;
  wsUrl?: string;
}

const extra = (Constants.expoConfig?.extra ?? {}) as Extra;

const DEFAULT_HOST = 'http://10.0.2.2:8000';

export const API_URL = process.env.EXPO_PUBLIC_API_URL ?? extra.apiUrl ?? DEFAULT_HOST;
export const WS_URL = process.env.EXPO_PUBLIC_WS_URL ?? extra.wsUrl ?? API_URL;

/** Matches `SOCKETIO_PATH` in `toktok/realtime/server.py`. */
export const SOCKET_PATH = '/ws/socket.io';

/**
 * Sent on every auth call so the server knows to return the refresh token in
 * the response body rather than setting an httpOnly cookie. Native clients
 * have no cookie jar we control; this one holds the token in the keychain.
 */
export const CLIENT_PLATFORM = 'android' as const;
