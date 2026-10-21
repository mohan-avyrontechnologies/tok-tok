/**
 * The API client for work Android starts, where there is no app running.
 *
 * ## Two clients, because there are two worlds
 *
 * `lib/api.ts` is the app's client. Its token comes from the in-memory
 * session that `AuthProvider` fills in on launch, and it waits at the session
 * gate until the provider has settled — which is exactly right for a request
 * made by a screen.
 *
 * A geofence crossing is not made by a screen. Android creates a process,
 * loads this bundle, calls the task registered under that name, and gives it
 * a few seconds. No component mounts. No provider runs. Nothing fills the
 * in-memory token and nothing opens the gate, so the app's client waited
 * there until the process was killed — and the log line that would have said
 * so sat on the line after the await.
 *
 * That one defect broke both background features at once, invisibly:
 *
 * - a place reminder never fired, because the crossing was never reported;
 * - a live share went dead the moment the app was backgrounded, because the
 *   fixes Android delivered were never uploaded.
 *
 * Both had been looked for in the wrong half: the geofence registration, the
 * battery settings, the permission grants, the sweep. All of those were fine.
 *
 * ## Why not make one client do both
 *
 * Because the honest difference is in how a token is obtained, and hiding it
 * would mean the app's client could spend the refresh token from a context
 * where the provider is also spending it. Refresh tokens rotate and are
 * single-use; two spenders sign the person out. `tokenForBackgroundWork`
 * takes the in-memory token whenever there is one — so a crossing that
 * arrives while the app is open refreshes nothing — and only exchanges the
 * stored refresh token in a process that has no session at all.
 *
 * Which makes this client safe to use from either world, and that matters:
 * `onFix` is called both by the OS task and by the foreground share.
 */
import { createApi } from '@toktok/api-client';

import { API_URL } from './config';
import { tokenForBackgroundWork } from './session';

export const backgroundApi = createApi({
  baseUrl: API_URL,
  getAccessToken: () => tokenForBackgroundWork(API_URL),
});
