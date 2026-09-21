/**
 * The parts of the app config that depend on where it is being built.
 *
 * `app.json` holds everything static — name, package, icons, permissions —
 * and stays a plain file so `eas init` can write the project id into it.
 * This layer adds the one thing that cannot be static: which backend the
 * build talks to.
 *
 * The rule it enforces is narrow and worth stating plainly. A debug build
 * run from Expo Go may fall back to the emulator's loopback alias, because
 * that is where a developer's API actually is. A build that produces an
 * installable APK may not: `10.0.2.2` means "the machine running the
 * emulator", and on a real phone it resolves to nothing at all. That failure
 * surfaces as a spinner and a network error with no hint of the cause, which
 * is exactly the trap this project has already fallen into once. So a
 * shipping build with no `EXPO_PUBLIC_API_URL` stops here, at config time,
 * with a sentence explaining what to set — rather than twenty minutes later
 * on a phone.
 */

import type { ConfigContext, ExpoConfig } from 'expo/config';

/**
 * The Android emulator's alias for the host machine's loopback. Fine for
 * `expo start`, useless in an APK.
 */
const EMULATOR_HOST = 'http://10.0.2.2:8000';

/** Addresses that only ever mean "this same device". */
const LOOPBACK =
  /^https?:\/\/(localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\]|10\.0\.2\.2|10\.0\.3\.2)(?::\d+)?(?:\/|$)/i;

function refuse(message: string): never {
  // Thrown rather than warned: a warning scrolls past in EAS build logs and
  // the APK ships anyway.
  throw new Error(`Tok-Tok: ${message}`);
}

/**
 * Where this build should look for the backend.
 *
 * @param shipping Whether the artefact is meant to leave this machine.
 */
function backendUrl(shipping: boolean): string {
  const configured = process.env.EXPO_PUBLIC_API_URL?.trim();

  if (!shipping) return configured || EMULATOR_HOST;

  if (!configured) {
    refuse(
      'this build produces an installable APK, so it needs a real backend address. ' +
        'Set EXPO_PUBLIC_API_URL — in the build profile in eas.json, or with ' +
        '`eas env:create`. A phone cannot reach your laptop on localhost.',
    );
  }
  if (!/^https?:\/\//i.test(configured)) {
    refuse(
      `EXPO_PUBLIC_API_URL is "${configured}", which is not a URL. It needs the ` +
        'scheme too — "http://host:8000", not "host:8000".',
    );
  }
  if (LOOPBACK.test(configured)) {
    refuse(
      `EXPO_PUBLIC_API_URL is ${configured}, which is an address that only means ` +
        '"this same device". Installed on a phone it reaches nothing. Use the ' +
        "host's address on the network, or a deployed URL.",
    );
  }
  return configured;
}

export default ({ config }: ConfigContext): ExpoConfig => {
  // EAS sets both of these. Absent means somebody is running `expo start` or
  // `expo export` locally, where the emulator fallback is the helpful answer.
  const shipping = process.env.EAS_BUILD === 'true' && process.env.EAS_BUILD_PROFILE !== 'development';

  const apiUrl = backendUrl(shipping);
  const wsUrl = process.env.EXPO_PUBLIC_WS_URL?.trim() || apiUrl;

  // Android has blocked plain HTTP since API 28 unless an app opts back in,
  // and Expo never opts in. A LAN backend on `http://` is the normal first
  // step for a self-hosted build, so the permission is granted — but only
  // when the URL actually needs it. Point this at `https://` and the APK
  // carries no cleartext permission at all.
  const needsCleartext = apiUrl.startsWith('http://') || wsUrl.startsWith('http://');

  return {
    ...config,
    name: config.name ?? 'Tok-Tok',
    slug: config.slug ?? 'toktok',
    plugins: [
      ...(config.plugins ?? []),
      ['expo-build-properties', { android: { usesCleartextTraffic: needsCleartext } }],
    ],
    extra: {
      ...config.extra,
      // Read by `lib/config.ts`. Metro also inlines `EXPO_PUBLIC_*` directly
      // into the bundle; this copy is what makes the value visible to
      // `expo config` and so auditable before a build runs.
      apiUrl,
      wsUrl,
    },
  };
};
