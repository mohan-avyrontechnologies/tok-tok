/**
 * Choosing something to attach, and recording a voice note in place.
 *
 * ## Why a sheet rather than more buttons in the composer
 *
 * The composer already has two controls and they already swap — send when there
 * is text, microphone when there is not. That microphone is *not* this: it
 * opens `VoiceSheet`, which transcribes an utterance and routes it to whoever
 * you named, and it is a headline feature of this product. Overloading it with
 * "record a voice note" would make one button mean two different things
 * depending on nothing the person can see.
 *
 * So attachments get a paperclip, and the paperclip opens three choices. That
 * is also what every phone messenger does, which is worth something on its own.
 *
 * ## Why images come through the document picker
 *
 * `expo-image-picker` is not a dependency of this app and adding it is a native
 * change — the module would not exist in the installed build until the APK was
 * rebuilt, so "pick a photo" would throw on every phone already carrying
 * Tok-Tok. `expo-document-picker` is already here, already in the build, and
 * filtered to the server's image types it opens the system picker with Photos
 * among its sources. The gallery-first experience is the thing given up, and it
 * is recoverable later by adding the module in a release that rebuilds anyway.
 */
import { useState } from 'react';
import { ActivityIndicator, Pressable, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import Animated, { FadeIn, SlideInDown, SlideOutDown } from 'react-native-reanimated';
import * as DocumentPicker from 'expo-document-picker';

import { Button } from '@/components/ui';
import {
  PICKABLE_DOCUMENT_TYPES,
  PICKABLE_IMAGE_TYPES,
  attachmentProblem,
} from '@/lib/attachments';
import { useTheme, type as typeScale } from '@/lib/theme';
import { formatDuration } from '@/lib/voice';
import { VOICE_NOTE_MIME, useVoiceNoteRecorder, type VoiceNoteTake } from '@/lib/voice-note';
import { aroundSystemUi } from '@/lib/system-ui';

/** What the sheet hands back. A voice take also carries its duration and peaks. */
export interface Chosen {
  uri: string;
  mimeType: string;
  name: string | null;
  size: number | null;
  voice?: { durationMs: number; peaks: number[] };
}

export function AttachSheet({
  onClose,
  onChosen,
  onLocation,
}: {
  onClose: () => void;
  onChosen: (chosen: Chosen) => void;
  /**
   * Chosen "Location".
   *
   * Handed up rather than handled here, because a location is not a
   * `Chosen`: there is no file, nothing is uploaded, and the flow that
   * follows asks for a permission and may show two disclosure screens. The
   * sheet's job is choosing; `LocationShareSheet` owns the rest.
   */
  onLocation?: () => void;
}) {
  const theme = useTheme();
  const insets = useSafeAreaInsets();
  const recorder = useVoiceNoteRecorder();

  const [picking, setPicking] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function pick(types: readonly string[]) {
    if (picking) return;
    setError(null);
    setPicking(true);
    try {
      // Android's window, not ours — see `system-ui.ts`.
      const picked = await aroundSystemUi(
        () =>
        DocumentPicker.getDocumentAsync({
          type: [...types],
          // Copied, because a content:// URI handed straight to the uploader
          // can be revoked the moment the picker closes.
          copyToCacheDirectory: true,
        }),
        'attach-picker',
      );
      if (picked.canceled || !picked.assets?.length) return;

      const asset = picked.assets[0]!;
      // Refused here, before a ticket and before any bytes move. The picker's
      // type filter is a hint the system is free to ignore, so this is not
      // belt and braces — a file picked "all files" style arrives here.
      const problem = attachmentProblem(asset.mimeType, asset.size ?? null);
      if (problem) {
        setError(problem);
        return;
      }

      onChosen({
        uri: asset.uri,
        mimeType: asset.mimeType ?? '',
        name: asset.name ?? null,
        size: asset.size ?? null,
      });
    } catch {
      setError('That file could not be opened.');
    } finally {
      setPicking(false);
    }
  }

  async function finishRecording() {
    const take: VoiceNoteTake | null = await recorder.stop();
    if (!take) return;
    onChosen({
      uri: take.uri,
      mimeType: VOICE_NOTE_MIME,
      name: null,
      size: null,
      voice: { durationMs: take.durationMs, peaks: take.peaks },
    });
  }

  function dismiss() {
    // Cancelled rather than left running: the sheet closing is the end of the
    // recording whether or not anybody pressed stop, and a recorder still
    // holding the microphone behind a closed sheet is the exact failure
    // `lib/audio.ts` exists to prevent.
    if (recorder.recording) recorder.cancel();
    onClose();
  }

  const shown = error ?? recorder.error;

  return (
    <View style={{ position: 'absolute', inset: 0, justifyContent: 'flex-end' }}>
      <Animated.View entering={FadeIn.duration(180)} style={{ position: 'absolute', inset: 0 }}>
        <Pressable
          accessibilityLabel="Dismiss"
          onPress={dismiss}
          style={{ flex: 1, backgroundColor: 'rgba(13,27,30,0.45)' }}
        />
      </Animated.View>

      <Animated.View
        entering={SlideInDown.springify().damping(34).stiffness(320)}
        exiting={SlideOutDown.duration(180)}
        style={[
          {
            backgroundColor: theme.color.surface,
            borderTopLeftRadius: theme.radius.xl,
            borderTopRightRadius: theme.radius.xl,
            padding: theme.space[6],
            paddingBottom: insets.bottom + theme.space[6],
            gap: theme.space[5],
          },
          theme.shadow.sheet,
        ]}
      >
        <View
          style={{
            alignSelf: 'center',
            width: 36,
            height: 4,
            borderRadius: 2,
            backgroundColor: theme.color.rule,
          }}
        />

        {recorder.recording ? (
          <RecordingView recorder={recorder} />
        ) : (
          <>
            <Text style={[typeScale.heading, { color: theme.color.ink }]}>Attach</Text>

            <View style={{ gap: theme.space[2] }}>
              <Choice
                label="Photo"
                detail="A picture from this phone"
                onPress={() => void pick(PICKABLE_IMAGE_TYPES)}
                disabled={picking}
              />
              <Choice
                label="File"
                detail="A PDF, document or spreadsheet"
                onPress={() => void pick(PICKABLE_DOCUMENT_TYPES)}
                disabled={picking}
              />
              {onLocation && (
                <Choice
                  label="Location"
                  detail="Send a pin, or share live"
                  onPress={() => {
                    onClose();
                    onLocation();
                  }}
                  disabled={picking}
                />
              )}
              <Choice
                label="Voice note"
                detail="Record and send it as sound"
                onPress={() => {
                  setError(null);
                  void recorder.start();
                }}
                disabled={picking}
              />
            </View>

            {picking && <ActivityIndicator size="small" color={theme.color.inkSoft} />}
          </>
        )}

        {shown && (
          <Text
            accessibilityRole="alert"
            style={[typeScale.caption, { color: theme.color.danger }]}
          >
            {shown}
          </Text>
        )}

        {recorder.recording ? (
          <View style={{ flexDirection: 'row', gap: theme.space[3] }}>
            <Button
              label="Discard"
              variant="ghost"
              onPress={() => {
                recorder.cancel();
                recorder.clearError();
              }}
              style={{ flex: 1 }}
            />
            <Button label="Send" onPress={() => void finishRecording()} style={{ flex: 1 }} />
          </View>
        ) : (
          <Button label="Cancel" variant="ghost" onPress={dismiss} />
        )}
      </Animated.View>
    </View>
  );
}

function Choice({
  label,
  detail,
  onPress,
  disabled,
}: {
  label: string;
  detail: string;
  onPress: () => void;
  disabled?: boolean;
}) {
  const theme = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${label}. ${detail}`}
      onPress={onPress}
      disabled={disabled}
      android_ripple={{ color: theme.color.ruleSoft }}
      style={{
        paddingVertical: theme.space[3],
        paddingHorizontal: theme.space[4],
        borderRadius: theme.radius.md,
        borderWidth: 1,
        borderColor: theme.color.rule,
        opacity: disabled ? 0.5 : 1,
        gap: 1,
      }}
    >
      <Text style={[typeScale.bodyMedium, { color: theme.color.ink }]}>{label}</Text>
      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>{detail}</Text>
    </Pressable>
  );
}

/**
 * While recording.
 *
 * The bars are the live level, so somebody can see the microphone is hearing
 * them — the thing that, until this release, the voice sheet only appeared to
 * do. They show the most recent readings rather than the whole take, because a
 * three-minute note compressed into one row of bars stops moving in any way the
 * eye can follow.
 */
function RecordingView({
  recorder,
}: {
  recorder: ReturnType<typeof useVoiceNoteRecorder>;
}) {
  const theme = useTheme();
  const recent = recorder.peaks.slice(-40);

  return (
    <View style={{ gap: theme.space[3] }}>
      <Text style={[typeScale.heading, { color: theme.color.ink }]}>Recording</Text>

      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 2, height: 48 }}>
        {recent.length === 0 ? (
          <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>Listening…</Text>
        ) : (
          recent.map((value, index) => (
            <View
              key={index}
              style={{
                flex: 1,
                height: Math.max(4, Math.min(48, value * 48)),
                borderRadius: 1.5,
                backgroundColor: theme.color.accent,
              }}
            />
          ))
        )}
      </View>

      <Text
        style={[
          typeScale.body,
          { color: theme.color.inkSoft, fontVariant: ['tabular-nums'] },
        ]}
      >
        {formatDuration(recorder.elapsedMs)}
      </Text>

      {/* Why the counter stopped. Without this the bars freezing and the clock
          stopping read as the recorder having crashed, when in fact the take is
          complete and ready to send. */}
      {recorder.atLimit && (
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
          Ten minutes is the longest a voice note can be. Send it or discard it.
        </Text>
      )}
    </View>
  );
}
