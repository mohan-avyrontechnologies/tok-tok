/**
 * A call recording, shared in from the phone's own dialer.
 *
 * Tok-Tok does not record cellular calls — Android does not let any ordinary
 * app near that audio, and the ways around it are either rooted firmware or a
 * banned use of the accessibility API. What it can do is read a recording the
 * phone's dialer already made, because that arrives as an ordinary file the
 * person chose to send.
 *
 * So this screen exists to be the moment of choosing. It is deliberately a
 * confirmation and not an automatic import:
 *
 *   - A call has a second person in it who did not tap Share. Importing
 *     silently would upload their voice to a server on the strength of a
 *     mis-tap in a share sheet.
 *   - The share sheet is full of neighbours. Tok-Tok sitting next to
 *     WhatsApp means it will be tapped by accident, and the recovery for that
 *     should be a Discard button rather than a deletion.
 *   - It is the only place the language can be chosen, and the language
 *     decides what the summary comes back in.
 *
 * Playback before importing is the other half of the same idea: the filename
 * of a call recording says who and when, and nothing about whether this is the
 * call you meant. Twenty seconds of listening settles it.
 */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { ScrollView, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useRouter } from 'expo-router';
import { useAudioPlayer, useAudioPlayerStatus } from 'expo-audio';
import { useShareIntentContext } from 'expo-share-intent';

import { Button, Field, Screen } from '@/components/ui';
import { formatDuration, useRecordings } from '@/lib/recordings';
import { judgeSharedFile, type SharedFile } from '@/lib/shared-audio';
import { useTheme, type as typeScale } from '@/lib/theme';

/** What the summary comes back in, which need not be what was spoken. */
const LANGUAGES = [
  { code: 'en-IN', label: 'English' },
  { code: 'hi-IN', label: 'Hindi' },
  { code: 'te-IN', label: 'Telugu' },
] as const;

function megabytes(bytes: number | null): string {
  if (bytes === null || bytes <= 0) return '';
  const mb = bytes / (1024 * 1024);
  return mb < 0.1 ? '<0.1 MB' : `${mb.toFixed(1)} MB`;
}

export default function ImportCallScreen() {
  const theme = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const flow = useRecordings();
  const { shareIntent, resetShareIntent } = useShareIntentContext();

  const [language, setLanguage] = useState<string>('en-IN');
  const [title, setTitle] = useState('');
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);

  const file: SharedFile | null = shareIntent?.files?.[0] ?? null;

  // A default title from the filename, and a fallback for the recorders that
  // name everything the same thing.
  const verdict = useMemo(
    () => (file ? judgeSharedFile(file, 'Shared call') : null),
    [file],
  );

  useEffect(() => {
    if (verdict?.ok) setTitle(verdict.title);
  }, [verdict]);

  // Playing the file from where it already is. Nothing is uploaded until
  // Import, so this is the local copy the share put in the cache.
  const player = useAudioPlayer(verdict?.ok && file?.path ? { uri: file.path } : null);
  const status = useAudioPlayerStatus(player);

  const leave = useCallback(() => {
    resetShareIntent();
    router.replace('/(app)/recordings');
  }, [resetShareIntent, router]);

  const onImport = useCallback(async () => {
    if (!verdict?.ok || !file?.path) return;
    setBusy(true);
    setFailed(null);
    const result = await flow.importShared({
      uri: file.path,
      mimeType: verdict.mimeType,
      language,
      title: title.trim() || verdict.title,
    });
    setBusy(false);
    if (typeof result === 'string') {
      // Stay on the screen. The file is still here and still shareable, and
      // throwing the person back to the list would lose it.
      setFailed(result);
      return;
    }
    leave();
  }, [file, flow, language, leave, title, verdict]);

  return (
    <Screen>
      <ScrollView
        contentContainerStyle={{
          padding: theme.space[4],
          paddingTop: insets.top + theme.space[3],
          paddingBottom: insets.bottom + theme.space[6],
          gap: theme.space[4],
        }}
      >
        <View style={{ gap: theme.space[1] }}>
          <Text style={[typeScale.display, { color: theme.color.ink }]}>Import a call</Text>
          <Text style={[typeScale.caption, { color: theme.color.inkMid }]}>
            Your phone recorded this. Tok-Tok will transcribe it, tell the
            speakers apart, and pull out what was agreed.
          </Text>
        </View>

        {!file ? (
          <View style={{ gap: theme.space[3] }}>
            <Text style={[typeScale.body, { color: theme.color.inkMid }]}>
              Nothing was shared. Open a call recording in your phone&apos;s
              dialer or Files app, tap Share, and choose Tok-Tok.
            </Text>
            <Button label="Back to recordings" variant="ghost" onPress={leave} />
          </View>
        ) : verdict && !verdict.ok ? (
          <View style={{ gap: theme.space[3] }}>
            <View
              style={{
                padding: theme.space[4],
                borderRadius: theme.radius.lg,
                borderWidth: 1,
                borderColor: theme.color.danger,
                backgroundColor: theme.color.dangerWash,
              }}
            >
              <Text style={[typeScale.body, { color: theme.color.ink }]}>{verdict.reason}</Text>
            </View>
            {file.fileName ? (
              <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
                {file.fileName}
                {file.mimeType ? ` · ${file.mimeType}` : ''}
              </Text>
            ) : null}
            <Button label="Discard" variant="ghost" onPress={leave} />
          </View>
        ) : verdict?.ok ? (
          <>
            {/* What arrived, stated plainly. Somebody who mis-tapped the share
                sheet needs to recognise this as the wrong file at a glance. */}
            <View
              style={{
                padding: theme.space[4],
                borderRadius: theme.radius.lg,
                borderWidth: 1,
                borderColor: theme.color.rule,
                backgroundColor: theme.color.surface,
                gap: theme.space[2],
              }}
            >
              <Text style={[typeScale.label, { color: theme.color.ink }]} numberOfLines={2}>
                {file.fileName ?? 'Shared recording'}
              </Text>
              <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
                {[verdict.mimeType, megabytes(verdict.claimedSize)].filter(Boolean).join(' · ')}
              </Text>

              <View
                style={{ flexDirection: 'row', alignItems: 'center', gap: theme.space[3] }}
              >
                <Button
                  label={status.playing ? 'Pause' : 'Play'}
                  variant="ghost"
                  onPress={() => (status.playing ? player.pause() : player.play())}
                />
                <Text style={[typeScale.caption, { color: theme.color.inkMid }]}>
                  {status.duration
                    ? `${formatDuration(status.currentTime * 1000)} / ${formatDuration(status.duration * 1000)}`
                    : 'Listen before importing'}
                </Text>
              </View>
            </View>

            <Field
              label="Name"
              value={title}
              onChangeText={setTitle}
              placeholder="Shared call"
              hint="Rename it later from the list if you like."
              editable={!busy}
            />

            <View style={{ gap: theme.space[2] }}>
              <Text style={[typeScale.label, { color: theme.color.inkMid }]}>Summary language</Text>
              <View style={{ flexDirection: 'row', gap: theme.space[2] }}>
                {LANGUAGES.map((option) => {
                  const selected = option.code === language;
                  return (
                    <Button
                      key={option.code}
                      label={option.label}
                      variant={selected ? 'primary' : 'ghost'}
                      onPress={() => setLanguage(option.code)}
                      disabled={busy}
                    />
                  );
                })}
              </View>
            </View>

            {failed ? (
              <Text style={[typeScale.caption, { color: theme.color.danger }]}>{failed}</Text>
            ) : null}

            <View style={{ gap: theme.space[2] }}>
              <Button
                label={busy ? 'Importing…' : 'Import as a call'}
                onPress={() => void onImport()}
                loading={busy}
                disabled={busy}
              />
              <Button label="Discard" variant="ghost" onPress={leave} disabled={busy} />
            </View>

            {/* The second person in the call never agreed to this. Saying so
                once, here, is the least a workplace app can do. */}
            <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
              Importing uploads this recording to Tok-Tok so it can be
              transcribed. Make sure whoever else was on the call is content
              for it to be kept.
            </Text>
          </>
        ) : null}
      </ScrollView>
    </Screen>
  );
}
