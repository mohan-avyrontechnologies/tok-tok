/**
 * A recording made by some other app, shared in.
 *
 * Tok-Tok does not record cellular calls — Android does not let any ordinary
 * app near that audio, and the ways around it are either rooted firmware or a
 * banned use of the accessibility API. Nor can it record a Zoom, Meet or
 * Teams call: their audio is `USAGE_VOICE_COMMUNICATION`, which media
 * projection excludes by design, and reaching for the microphone instead
 * would take it *from* the call, since Android lets exactly one ordinary app
 * capture at a time.
 *
 * What it can do is read a recording those apps already made, because that
 * arrives as an ordinary file the person chose to send. Every one of them —
 * the dialer, Zoom, Meet, Teams — can export one. That makes this screen the
 * whole answer to "can Tok-Tok do my Zoom calls", and the reason it asks what
 * the recording *was* rather than assuming.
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

import { LANGUAGES as LANGUAGE_CHOICES, normaliseLanguage } from '@toktok/contracts';

import { Button, Field, Screen } from '@/components/ui';
import { formatDuration, useRecordings } from '@/lib/recordings';
import { judgeSharedFile, type SharedFile } from '@/lib/shared-audio';
import { useTheme, type as typeScale } from '@/lib/theme';
import { useAuth } from '@/lib/auth';

/** What the summary comes back in, which need not be what was spoken. */
/** From the shared list, labelled in each language's own script. */
const LANGUAGES = LANGUAGE_CHOICES.map((choice) => ({
  code: choice.tag,
  label: choice.nativeName,
}));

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

  // Theirs, not English. See the note in `recordings.tsx`: this defaulted
  // to English for everybody, which made the profile setting a decoration.
  const { user } = useAuth();
  const [language, setLanguage] = useState<string>(() =>
    normaliseLanguage(user?.default_recording_language ?? user?.preferred_language),
  );
  const [title, setTitle] = useState('');
  // Defaulted to a call because the dialer is the common case, and because a
  // meeting mis-filed as a call is a filter away from being found either way.
  const [kind, setKind] = useState<'meeting' | 'call'>('call');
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
      kind,
      // The player has already loaded the file to offer playback, so its
      // duration is known here and free. Seconds to milliseconds, and null
      // when the platform never reported one.
      durationMs: status.duration ? Math.round(status.duration * 1000) : null,
    });
    setBusy(false);
    if (typeof result === 'string') {
      // Stay on the screen. The file is still here and still shareable, and
      // throwing the person back to the list would lose it.
      setFailed(result);
      return;
    }
    leave();
  }, [file, flow, kind, language, leave, status.duration, title, verdict]);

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
          <Text style={[typeScale.display, { color: theme.color.ink }]}>Import a recording</Text>
          <Text style={[typeScale.caption, { color: theme.color.inkMid }]}>
            Something else recorded this — your dialer, Zoom, Meet. Tok-Tok
            will transcribe it, tell the speakers apart, and pull out what was
            agreed.
          </Text>
        </View>

        {!file ? (
          <View style={{ gap: theme.space[3] }}>
            <Text style={[typeScale.body, { color: theme.color.inkMid }]}>
              Nothing was shared. Open a recording — in your phone&apos;s dialer,
              in Zoom or Meet, or in Files — tap Share, and choose Tok-Tok.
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

            {/* Which it was. The share sheet cannot say — a dialer recording
                and a Zoom export are the same kind of file — and the filter on
                the Recordings list is the only thing that reads this. */}
            <View style={{ gap: theme.space[2] }}>
              <Text style={[typeScale.label, { color: theme.color.inkMid }]}>What was it?</Text>
              <View style={{ flexDirection: 'row', gap: theme.space[2] }}>
                {(['call', 'meeting'] as const).map((option) => (
                  <Button
                    key={option}
                    label={option === 'call' ? 'A call' : 'A meeting'}
                    variant={kind === option ? 'primary' : 'ghost'}
                    onPress={() => setKind(option)}
                    disabled={busy}
                  />
                ))}
              </View>
            </View>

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
                label={busy ? 'Importing…' : kind === 'call' ? 'Import as a call' : 'Import as a meeting'}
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
