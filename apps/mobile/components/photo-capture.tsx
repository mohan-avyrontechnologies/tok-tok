/**
 * "Take photo", and the look at it before it is sent.
 *
 * The preview is the point of this component. `launchCameraAsync` hands back
 * a file and nothing else: whether the page is in frame, whether a thumb is
 * over the total, whether the flash blew out the figures — none of that is
 * knowable until somebody looks. Without a look, the only way to find out a
 * photograph was unreadable is to pay for a vision call and read the answer
 * it invented from a blur.
 *
 * So: capture, show it, and offer the two answers that make sense. Retake
 * reopens the camera and costs nothing. Use is the only thing that spends.
 */
import { useState } from 'react';
import { Image, Modal, Pressable, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Button } from '@/components/ui';
import { takePhoto, type CaptureResult } from '@/lib/camera';
import { useTheme, type as typeScale } from '@/lib/theme';

export function PhotoCaptureButton({
  onUse,
  disabled = false,
  busyLabel,
}: {
  /** Send it. Resolves when the upload has finished, one way or another. */
  onUse: (uri: string) => Promise<unknown>;
  disabled?: boolean;
  /** What the screen is doing, when it is doing something. */
  busyLabel?: string | null;
}) {
  const theme = useTheme();
  const insets = useSafeAreaInsets();

  const [preview, setPreview] = useState<string | null>(null);
  const [opening, setOpening] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function open() {
    if (opening) return;
    setOpening(true);
    setProblem(null);
    try {
      const result: CaptureResult = await takePhoto();
      switch (result.kind) {
        case 'captured':
          setPreview(result.uri);
          break;
        case 'cancelled':
          // Said deliberately: nothing. Backing out of the camera is an
          // answer, and an error under the button for it would be the app
          // arguing with a decision.
          break;
        case 'denied':
        case 'unavailable':
          setProblem(result.message);
          break;
      }
    } finally {
      setOpening(false);
    }
  }

  async function use() {
    const uri = preview;
    if (!uri) return;
    // Closed first. The upload can take a few seconds while the server reads
    // the image, and holding a full-screen preview over the list for that
    // long reads as the tap not having registered.
    setPreview(null);
    await onUse(uri);
  }

  return (
    <>
      <Button
        label={opening ? 'Opening the camera…' : 'Take photo'}
        variant="ghost"
        onPress={() => void open()}
        disabled={disabled || opening}
      />

      {problem ? (
        <Text
          accessibilityRole="alert"
          style={[typeScale.caption, { color: theme.color.danger }]}
        >
          {problem}
        </Text>
      ) : null}

      <Modal
        visible={preview !== null}
        animationType="slide"
        // Android's back gesture must close this, or the only way out of a
        // bad photograph is to send it.
        onRequestClose={() => setPreview(null)}
        statusBarTranslucent
      >
        <View
          style={{
            flex: 1,
            backgroundColor: theme.color.ground,
            paddingTop: insets.top + theme.space[3],
            paddingBottom: insets.bottom + theme.space[4],
            paddingHorizontal: theme.space[4],
            gap: theme.space[3],
          }}
        >
          <View style={{ flexDirection: 'row', alignItems: 'center' }}>
            <Text style={[typeScale.title, { color: theme.color.ink, flex: 1 }]}>
              Use this photo?
            </Text>
            <Pressable
              onPress={() => setPreview(null)}
              hitSlop={12}
              accessibilityRole="button"
              accessibilityLabel="Close"
            >
              <Text style={[typeScale.body, { color: theme.color.inkSoft }]}>Close</Text>
            </Pressable>
          </View>

          <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
            Check the whole page is in frame and the writing is legible.
          </Text>

          {preview ? (
            <Image
              source={{ uri: preview }}
              // `contain`, not `cover`: a cropped preview would hide exactly
              // the edge of the page this screen exists to let somebody check.
              resizeMode="contain"
              style={{
                flex: 1,
                borderRadius: theme.radius.lg,
                backgroundColor: theme.color.surface,
              }}
              accessibilityLabel="The photo you just took"
            />
          ) : null}

          <View style={{ flexDirection: 'row', gap: theme.space[3] }}>
            <Button
              label="Retake"
              variant="ghost"
              onPress={() => {
                setPreview(null);
                void open();
              }}
              style={{ flex: 1 }}
            />
            <Button
              label={busyLabel ?? 'Use photo'}
              onPress={() => void use()}
              disabled={Boolean(busyLabel)}
              style={{ flex: 1 }}
            />
          </View>
        </View>
      </Modal>
    </>
  );
}
