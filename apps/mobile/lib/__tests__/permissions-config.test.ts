/**
 * No plugin may quietly remove a permission the app needs.
 *
 * This is the test that would have caught the microphone outage at its
 * source, a build earlier than the one that shipped it.
 *
 * Expo config plugins take a permission string for the iOS usage
 * description — and read `false` as an instruction to *block* it. Not "skip
 * it", not "leave it alone": `withBlockedPermissions`, which writes
 * `tools:node="remove"` into the merged manifest and beats every other
 * declaration, including `android.permissions` and whatever another plugin
 * asked for.
 *
 * So `microphonePermission: false` on the image-picker — written to mean
 * "the picker does not record video, it has no use for the mic" — stripped
 * `RECORD_AUDIO` from the whole app. Voice messages, voice notes and spoken
 * reminders all stopped, and all three said the microphone was turned off
 * in Settings, where there was no microphone entry to turn on because the
 * app had never declared one.
 *
 * Nothing failed. The build succeeded, the app ran, and three features
 * died silently. Hence a test on the configuration rather than on the code.
 */

import config from '../../app.json';

/** Flags a plugin reads as "block this permission app-wide". */
const BLOCKING_FLAGS = ['microphonePermission', 'cameraPermission'] as const;

/** What this app cannot work without. */
const REQUIRED = [
  'android.permission.RECORD_AUDIO',
  'android.permission.CAMERA',
  'android.permission.INTERNET',
  'android.permission.POST_NOTIFICATIONS',
  // The app lock. Added by the expo-local-authentication plugin as well,
  // and listed here anyway: this app has already lost a permission to a
  // plugin once, silently, and the only reason it was found was somebody
  // reporting that voice messages had stopped.
  'android.permission.USE_BIOMETRIC',
];

const expo = config.expo as {
  android: { permissions: string[]; versionCode: number };
  runtimeVersion: string;
  plugins: (string | [string, Record<string, unknown>])[];
};

describe('the permissions this app declares', () => {
  it.each(REQUIRED)('declares %s', (permission) => {
    expect(expo.android.permissions).toContain(permission);
  });
});

describe('no plugin blocks one of them', () => {
  const configured = expo.plugins.filter(
    (entry): entry is [string, Record<string, unknown>] => Array.isArray(entry),
  );

  it.each(configured.map((entry) => [entry[0], entry[1]] as const))(
    '%s sets no permission flag to false',
    (_name, options) => {
      for (const flag of BLOCKING_FLAGS) {
        // `false` is not "we do not need it here". It removes the
        // permission from the manifest for every other plugin too. A
        // string — the iOS usage description — is the way to say nothing
        // on Android.
        expect(options[flag]).not.toBe(false);
      }
    },
  );

  it('states the microphone purpose rather than suppressing it', () => {
    const picker = configured.find(([name]) => name === 'expo-image-picker');
    expect(picker).toBeDefined();
    expect(typeof picker![1].microphonePermission).toBe('string');
  });
});

describe('the build identity moves when the native side does', () => {
  it('has a runtime version past the one that shipped without the microphone', () => {
    // A permission cannot be added by an over-the-air update: the manifest
    // is baked into the APK. Shipping this as JavaScript only would have
    // left every installed build exactly as broken, with the fix appearing
    // to have been delivered.
    expect(Number(expo.runtimeVersion)).toBeGreaterThanOrEqual(9);
  });

  it('installs over the build it replaces', () => {
    expect(expo.android.versionCode).toBeGreaterThanOrEqual(22);
  });
});
