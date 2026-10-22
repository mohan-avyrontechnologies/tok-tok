/**
 * The parts of the app config that depend on where it is being built.
 *
 * `app.json` holds everything static — name, package, icons, permissions —
 * and stays a plain file so `eas init` can write the project id into it.
 * This layer adds the one thing that cannot be static: which backend the
 * build talks to.
 *
 * ## Why runtimeVersion is a hand-written number
 *
 * `app.json` cannot hold a comment, so the reasoning lives here.
 *
 * An over-the-air update replaces the JavaScript in an installed app without
 * a new APK. `runtimeVersion` decides which installed builds an update may
 * reach, and getting it wrong ships a crash rather than a fix: JavaScript
 * written against a native module reaching a build that does not contain it
 * loads fine and then dies on the first call.
 *
 * **So bump this number whenever the native side changes** — a new native
 * dependency, a new permission, an Expo SDK upgrade. Old builds stop being
 * offered updates, which is the correct answer, and a new APK is required.
 * Changing only JavaScript leaves it alone, and the update reaches every
 * installed build in about a minute.
 *
 * The two automatic policies were both tried and neither fits:
 *
 * `appVersion` keys on `version` — "0.1.0" here. That does not move when
 * `versionCode` does, so every build ever made would share one runtime
 * version and a native change would silently reach builds without it. It
 * trades this explicit number for a field that people change for unrelated
 * reasons, which is worse, not better.
 *
 * `fingerprint` hashes the native project, which is exactly the right idea
 * and does not survive this repository being a monorepo. EAS computes the
 * hash again on its own machine and refuses the build when the two disagree
 * — rightly, since updates published here would not match what was built.
 * They disagree over 206 files, every one of them under `../../node_modules`,
 * because dependencies hoisted to the workspace root sit at different paths
 * in EAS's install than in a local one. Silencing those paths would hollow
 * out the very thing the fingerprint is for.
 *
 * A number a person maintains is worse than one a machine derives. It is
 * better than one a machine derives wrongly.
 *
 * ## Bump it with the build, never before it
 *
 * Stated as a rule because breaking it has now cost real days. The number
 * went to 18 ahead of build 32, which was correct in itself — build 32 has a
 * native change in it. What followed was not: twelve files of pure
 * JavaScript were then published at runtime 18, where the only installed
 * build in the world, build 31, could never be *offered* them. The phone
 * reported itself up to date and was missing the fix for every bug it was
 * being asked to test — a place-reminder control that was not there, a
 * delete action that was not there — and each absence looked like a fresh
 * bug rather than an undelivered one.
 *
 * So: the bump and the build go together, in that order, and nothing is
 * published in between. If an update is pure JavaScript and works on the
 * installed build, it belongs at the installed build's runtime.
 *
 * It went back to 17 for that reason and is now **19**, with build 33, for a
 * native change that genuinely needs one: a new notification sound. The
 * half-second chime is a file in `res/raw`, which only a build can contain —
 * and `AnnounceSpeakerService` reads a new `announce_chime` flag to know not
 * to duck it and to start speaking after it. Neither half can arrive over the
 * air.
 *
 * 18 is skipped deliberately. Build 32 was published at 18 and never
 * installed; reusing the number would mean two different native builds
 * sharing one runtime, which is the exact confusion this number exists to
 * prevent.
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

import { existsSync, readdirSync } from 'node:fs';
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

/**
 * The spoken announcement clips, as notification sounds.
 *
 * `expo-notifications`' plugin copies each of these into `res/raw` at build
 * time, which is where Android looks when a channel names a sound. Without
 * it the channels resolve to nothing and every announcement arrives with
 * the default notification tone — delivered, but not spoken.
 *
 * Read off disk rather than listed by hand. There are eighteen, one per
 * announcing category per language, and a hand-written list would go stale
 * the first time a language is added — silently, because a missing sound
 * is a fallback and not an error.
 *
 * Generated by `scripts/generate_announcement_clips.py`.
 */
function announcementSounds(): string[] {
  const dir = resolve(__dirname, "assets/announcements");
  if (!existsSync(dir)) {
    // eslint-disable-next-line no-console
    console.warn(
      "Tok-Tok: no assets/announcements, so announcements will arrive with " +
        "the default sound rather than spoken. Run " +
        "scripts/generate_announcement_clips.py to record them.",
    );
    return [];
  }
  return readdirSync(dir)
    .filter((name) => name.endsWith(".wav"))
    .map((name) => `./assets/announcements/${name}`);
}

/**
 * The reminder alarm, as a notification sound.
 *
 * Separate from the announcement clips because it answers a different
 * question: those say *what* arrived, this says *wake up*. It is also the
 * only sound whose length is load-bearing — Android plays a channel's sound
 * once and `FLAG_INSISTENT` is not reachable through `expo-notifications`,
 * so the file's thirty seconds *is* how long a reminder rings.
 *
 * Generated by `scripts/generate_alarm_sound.py` and committed. A missing
 * file is a warning rather than a failed build, for the same reason as the
 * clips: a reminder that rings with the default tone is worse than this one
 * and far better than a build nobody can make.
 */
function alarmSounds(): string[] {
  const path = resolve(__dirname, 'assets/sounds/reminder_alarm.wav');
  if (!existsSync(path)) {
    // eslint-disable-next-line no-console
    console.warn(
      'Tok-Tok: no assets/sounds/reminder_alarm.wav, so reminders will ring ' +
        'with the default notification tone rather than an alarm. Run ' +
        'scripts/generate_alarm_sound.py to make it.',
    );
    return [];
  }
  return ['./assets/sounds/reminder_alarm.wav'];
}

export default ({ config }: ConfigContext): ExpoConfig => {
  // Two ways a config becomes something other people install.
  //
  // `EAS_BUILD` covers an APK. `EAS_UPDATE_*` covers an over-the-air
  // update, and missing it cost a broken publish: `eas update` does *not*
  // read the `env` block of a build profile in eas.json, so the emulator
  // fallback below was quietly inlined into a bundle and shipped to a
  // real phone, pointing the whole app at 10.0.2.2. It answered 200 and
  // reached nothing.
  //
  // The address now lives in an EAS environment variable, which both
  // commands read. This check is the belt to that braces: an update built
  // without one refuses rather than shipping a loopback.
  const shipping =
    (process.env.EAS_BUILD === 'true' || process.env.EAS_UPDATE_BRANCH !== undefined) &&
    process.env.EAS_BUILD_PROFILE !== 'development';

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
      // The announcement clips, copied into res/raw so a notification
      // channel can name one as its sound. This is the whole mechanism for
      // speaking while the app is closed.
      ['expo-notifications', { sounds: [...announcementSounds(), ...alarmSounds()] }],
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
