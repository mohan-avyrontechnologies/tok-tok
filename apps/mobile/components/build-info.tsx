/**
 * What is actually running on this phone.
 *
 * ## Why this exists
 *
 * Three updates were published, three force-close cycles were done, and
 * nothing changed — because the phone had build 30 installed and every update
 * had been published at runtime 17, which build 30 cannot accept. A runtime
 * mismatch is not an error anybody sees: the update is never offered, so the
 * app launches from its embedded bundle and looks exactly like an app that is
 * up to date.
 *
 * Working that out took the channel mapping, the build list, the git history
 * of `app.json` and a reading of the `expo-updates` defaults. It should take
 * opening Settings.
 *
 * ## The two version numbers, which are the whole trick
 *
 * `Constants.platform.android.versionCode` comes from the installed binary
 * and **never changes for a given APK**. `Constants.expoConfig` comes from the
 * manifest, and an update replaces the manifest along with the JavaScript.
 *
 * So the two agreeing means no update has applied, and the two disagreeing is
 * proof that one has — without the app needing to know anything about what
 * has been published, which it cannot see.
 *
 * ## Why it is plain rows rather than a verdict
 *
 * A verdict would have to decide what "up to date" means, and the whole
 * problem was that the app has no way to know. It can report what it is
 * running; comparing that against what was published is somebody else's job,
 * and these are the four numbers that job needs.
 *
 * Uses only packages already in the build — `expo-constants` and
 * `expo-updates`. `expo-application` would be the tidier source for the
 * binary's version and is not installed, and adding it would need a native
 * build, which is exactly the thing this screen exists to avoid needing.
 */
import Constants from 'expo-constants';
import * as Updates from 'expo-updates';
import { Text, View } from 'react-native';

import { useTheme, type as typeScale } from '@/lib/theme';

export function BuildInfo() {
  const theme = useTheme();

  /** The installed APK. Fixed for the life of the install. */
  const binary = Constants.platform?.android?.versionCode ?? null;
  /** What the running manifest says, which an update replaces. */
  const manifest = Constants.expoConfig?.android?.versionCode ?? null;

  const rows: [string, string][] = [
    ['APK', binary === null ? 'unknown' : `build ${binary}`],
    ['Runtime', Updates.runtimeVersion ?? 'unknown'],
    ['Channel', Updates.channel ?? 'none'],
    [
      'Bundle',
      Updates.isEmbeddedLaunch
        ? `built in${manifest !== null ? ` (build ${manifest})` : ''}`
        : // Eight characters is enough to match a published id by eye and
          // short enough to read off a screen into a message.
          `${(Updates.updateId ?? 'unknown').slice(0, 8)}${
            Updates.createdAt ? ` · ${Updates.createdAt.toLocaleString()}` : ''
          }`,
    ],
  ];

  return (
    <View style={{ gap: theme.space[2] }}>
      <Text style={[typeScale.label, { color: theme.color.inkMid }]}>This build</Text>

      {rows.map(([label, value]) => (
        <View key={label} style={{ flexDirection: 'row', gap: theme.space[3] }}>
          <Text style={[typeScale.caption, { color: theme.color.inkSoft, width: 64 }]}>
            {label}
          </Text>
          <Text
            // Selectable, because the point of a diagnostic is to end up in a
            // message to somebody who can act on it.
            selectable
            style={[typeScale.caption, { color: theme.color.ink, flex: 1 }]}
          >
            {value}
          </Text>
        </View>
      ))}

      {Updates.isEmbeddedLaunch && (
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
          No update has applied. One arrives on the second launch after it is published — if
          this keeps saying &ldquo;built in&rdquo;, the update was published for a different
          runtime and a new APK is needed.
        </Text>
      )}
    </View>
  );
}
