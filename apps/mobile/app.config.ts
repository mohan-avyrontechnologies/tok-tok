/**
 * The parts of the app config that depend on where it is being built.
 *
 * `app.json` holds everything static — name, package, icons, permissions —
 * and stays a plain file so `eas init` can write the project id into it.
 * This layer adds the one thing that cannot be static: which backend the
 * build talks to.
 *
 * ## Why runtimeVersion uses the fingerprint policy
 *
 * `app.json` cannot hold a comment, so the reasoning lives here.
 *
 * An over-the-air update replaces the JavaScript in an installed app without
 * a new APK, which is the whole point — a one-line fix should not cost a
 * twenty-minute rebuild and a reinstall. `runtimeVersion` is what decides
 * which installed builds an update is allowed to reach, and getting it wrong
 * ships a crash rather than a fix.
 *
 * `eas update:configure` defaults to the `appVersion` policy, which keys on
 * the `version` field — "0.1.0" here. That field does not change when
 * `versionCode` does, so every build this project has ever made shares one
 * runtime version, and an update built against a new native module would be
 * offered to builds that do not contain it. The JavaScript would load, call
 * into a module that is not there, and crash on a phone that was working
 * five minutes earlier.
 *
 * `fingerprint` hashes the native project instead. Change only JavaScript
 * and the hash holds, so the update ships everywhere instantly. Add a native
 * module or a permission and the hash moves on its own, the update stops
 * being offered to older builds, and a new APK becomes required — which is
 * the correct answer, arrived at without anyone having to remember a rule.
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

import { existsSync } from 'node:fs';
import { resolve } from 'node:path';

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

/**
 * Firebase's own config file, which the Android build needs before this app
 * can ask FCM for a registration token.
 *
 * Absent is a legitimate state, not an error. Reminders ring from the phone's
 * own alarm manager with no server and no network involved, so a build with no
 * Firebase is a working build — it is only messages arriving while the app is
 * closed, and reminders created on another device, that go quiet. Refusing to
 * build over it would be refusing to ship the app because an optional feature
 * is unconfigured.
 *
 * Which is the opposite of the `EXPO_PUBLIC_API_URL` rule above, and the
 * difference is worth being explicit about: a wrong backend address produces
 * an app that does not work at all and gives no clue why. No Firebase produces
 * an app that works, minus one thing, and says so in the build log.
 *
 * The file is a per-project secret-ish artefact (it identifies the Firebase
 * project, not the service account) and is gitignored, so this checks for it
 * rather than assuming.
 */
const GOOGLE_SERVICES = 'google-services.json';

function googleServicesFile(): string | undefined {
  // On EAS, a file secret arrives as a path to somewhere in the build
  // machine's filesystem rather than as a file in the repository:
  //
  //   eas secret:create --scope project --name GOOGLE_SERVICES_JSON \
  //     --type file --value ./google-services.json
  //
  // Checked first, because a stale copy sitting in a developer's working tree
  // must not beat the one the build was configured with.
  const fromSecret = process.env.GOOGLE_SERVICES_JSON?.trim();
  if (fromSecret && existsSync(fromSecret)) return fromSecret;

  const path = resolve(__dirname, GOOGLE_SERVICES);
  if (existsSync(path)) return `./${GOOGLE_SERVICES}`;
  // eslint-disable-next-line no-console
  console.warn(
    `Tok-Tok: no ${GOOGLE_SERVICES} in apps/mobile and no GOOGLE_SERVICES_JSON ` +
      'secret, so this build cannot receive push. Reminders still ring from the ' +
      'local alarm; messages arriving while the app is closed will not. Download ' +
      'it from the Firebase console (Project settings -> Your apps -> Android) to ' +
      'enable push.',
  );
  return undefined;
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
  const googleServices = googleServicesFile();

  return {
    ...config,
    name: config.name ?? 'Tok-Tok',
    slug: config.slug ?? 'toktok',
    android: {
      ...config.android,
      // Only set when the file is there. Pointing at one that does not exist
      // fails the build with an error about a missing asset, which says
      // nothing about push being the thing that needed it.
      ...(googleServices ? { googleServicesFile: googleServices } : {}),
    },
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
