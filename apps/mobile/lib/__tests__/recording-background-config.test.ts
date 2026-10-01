/**
 * The half of background recording that is not code.
 *
 * `allowsBackgroundRecording: true` at runtime does nothing on its own. What
 * makes it work is the `expo-audio` config plugin writing a service into the
 * Android manifest:
 *
 *   <service android:name="expo.modules.audio.service.AudioRecordingService"
 *            android:foregroundServiceType="microphone" />
 *
 * plus FOREGROUND_SERVICE_MICROPHONE and POST_NOTIFICATIONS. Take the plugin
 * flag away and the JavaScript still compiles, the screen still says it is
 * recording, and the audio stops the moment the phone is locked. There is no
 * error anywhere — which is exactly why it is worth a test that fails loudly
 * in a second rather than a bug report from somebody's lost meeting.
 *
 * Asserted against `app.json` rather than a generated manifest because
 * generating one means running `expo prebuild` — half a minute, a network
 * fetch, and a `android/` directory this repo deliberately does not keep. The
 * plugin's own behaviour is Expo's to test; that it is switched on is ours.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

interface ExpoConfig {
  runtimeVersion: string;
  scheme?: string;
  android: { versionCode: number; permissions: string[] };
  plugins: (string | [string, Record<string, unknown>])[];
}

const config: ExpoConfig = JSON.parse(
  readFileSync(join(__dirname, '..', '..', 'app.json'), 'utf8'),
).expo;

function pluginOptions(name: string): Record<string, unknown> | null {
  for (const entry of config.plugins) {
    if (Array.isArray(entry) && entry[0] === name) return entry[1];
  }
  return null;
}

describe('the expo-audio plugin', () => {
  it('is configured to build the microphone foreground service', () => {
    expect(pluginOptions('expo-audio')).toMatchObject({ enableBackgroundRecording: true });
  });

  it('still explains what the microphone is for', () => {
    // The iOS usage string and the background flag live in the same object, and
    // rewriting that object is how the string gets dropped by accident.
    expect(pluginOptions('expo-audio')?.microphonePermission).toEqual(expect.any(String));
  });
});

describe('android permissions', () => {
  it('asks for notifications, which the foreground service cannot run without', () => {
    // The plugin appends this too. Declared here as well because it is not only
    // the service that needs it — push has asked for it since before any of
    // this — and a reader should not have to know the plugin's internals to see
    // that the app requests it.
    expect(config.android.permissions).toContain('android.permission.POST_NOTIFICATIONS');
  });

  it('asks for the microphone', () => {
    expect(config.android.permissions).toContain('android.permission.RECORD_AUDIO');
  });
});

describe('the expo-share-intent plugin', () => {
  it('registers Tok-Tok for shared audio and nothing else', () => {
    // This is what puts Tok-Tok in the share sheet when somebody taps Share on
    // a call recording their phone's dialer made. Widen it to "*/*" and the app
    // starts offering itself for every PDF and screenshot on the device, which
    // is both useless and the kind of overreach a reviewer notices.
    expect(pluginOptions('expo-share-intent')).toMatchObject({
      androidIntentFilters: ['audio/*'],
    });
  });

  it('leaves iOS alone', () => {
    // iOS sharing needs an app group, a share-extension target and a second
    // bundle identifier. None of that is wanted for an Android-only feature,
    // and switching it on silently adds all three to the build.
    expect(pluginOptions('expo-share-intent')).toMatchObject({ disableIOS: true });
  });

  it('keeps the scheme the plugin refuses to run without', () => {
    // The compatibility check throws at config time without one, which is a
    // failed build rather than a broken app — but only if it stays set.
    expect(config.scheme).toEqual(expect.any(String));
  });
});

describe('the native version markers', () => {
  it('has a runtimeVersion past the builds with no recording service', () => {
    // An over-the-air update reaching a build without the service would load
    // fine and then fail on the first background recording — the precise
    // failure the note in app.config.ts exists to prevent. Runtime version 1
    // is every build made before the service existed.
    expect(Number(config.runtimeVersion)).toBeGreaterThan(1);
  });

  it('has a versionCode past the last build without it', () => {
    expect(config.android.versionCode).toBeGreaterThan(13);
  });

  it('moved again for expo-speech, which is a new native module', () => {
    // Reading a summary aloud is on-device speech, so it is native code. An
    // over-the-air update carrying the Read aloud button to a build without
    // it would render a control that throws on the first press.
    expect(Number(config.runtimeVersion)).toBeGreaterThan(4);
    expect(config.android.versionCode).toBeGreaterThan(16);
  });

  it('moved again for the share-intent native change', () => {
    // A new intent filter and a new native module. An update reaching a build
    // without them would render an import screen nothing can ever open.
    expect(Number(config.runtimeVersion)).toBeGreaterThan(2);
    expect(config.android.versionCode).toBeGreaterThan(14);
  });
});
