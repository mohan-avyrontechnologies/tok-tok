/**
 * Showing what somebody sent, on a phone.
 *
 * Android rendered nothing for these. A picture, a PDF and a voice note all
 * arrived as a bubble with no text in it, because the server puts the words in
 * `body` and the file in `attachments` — and this app only ever read `body`.
 * The endpoints and the bytes have been there since the media module was built.
 *
 * Three kinds, matching `AttachmentOut.kind` and the web's `AttachmentView`:
 * a picture you can tap to open, a document card you can tap to download, and a
 * voice note with a waveform drawn from the peaks the sender's phone measured.
 *
 * ## Why every one of these fetches its own URL
 *
 * Storage is private. A download link is presigned and short-lived, so it
 * cannot be embedded in the message and has to be asked for when something is
 * actually going to be shown. `attachmentUrl` never throws for this reason:
 * a link that cannot be issued has to degrade to a placeholder, not take the
 * thread down.
 */
import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Image, Linking, Pressable, Text, View } from 'react-native';
import { useAudioPlayer, useAudioPlayerStatus } from 'expo-audio';

import type { components } from '@toktok/api-client';

import { AttachmentAnalysis } from '@/components/attachment-analysis';
import { bucketPeaks, formatBytes } from '@/lib/attachments';
import { attachmentUrl } from '@/lib/upload';
import { useTheme, type as typeScale } from '@/lib/theme';
import { formatDuration } from '@/lib/voice';
import { aroundSystemUi } from '@/lib/system-ui';

type Attachment = components['schemas']['AttachmentOut'];
type VoiceNote = components['schemas']['VoiceNoteOut'];

/** How many bars a voice note gets. More than this and they stop being legible. */
const BARS = 34;

export function AttachmentView({
  attachment,
  voice,
  mine,
}: {
  attachment: Attachment;
  voice?: VoiceNote | null;
  mine: boolean;
}) {
  // The file, and then — for the kinds Tok-Tok can read — the offer to read
  // it. Composed here rather than at the call site so every place that renders
  // an attachment gets the action, and so the two cannot drift apart.
  //
  // `AttachmentAnalysis` returns null for audio: a voice note's words come
  // from transcription rather than from reading a file.
  return (
    <View>
      {attachment.kind === 'audio' ? (
        <VoicePlayer attachment={attachment} voice={voice} mine={mine} />
      ) : attachment.kind === 'image' ? (
        <ImageAttachment attachment={attachment} />
      ) : (
        <DocumentCard attachment={attachment} />
      )}
      <AttachmentAnalysis attachment={attachment} />
    </View>
  );
}

// ---------------------------------------------------------------------------
// Pictures
// ---------------------------------------------------------------------------
function ImageAttachment({ attachment }: { attachment: Attachment }) {
  const theme = useTheme();
  const [source, setSource] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  /**
   * Whether a fresh link has already been tried for a load that failed.
   *
   * A download link is presigned and short-lived, and a thread on a phone stays
   * open far longer than one in a browser tab — so the commonest reason a
   * picture stops loading is that its link expired, not that the picture is
   * gone. Saying "no longer available" in that case is simply untrue, and the
   * fix is to ask for another link. Once, and counted in a ref, because the
   * failure handler runs on the retry too and an uncounted retry is a loop.
   */
  const retried = useRef(false);
  /** The loader, so the failure handler can re-run it without repeating it. */
  const reload = useRef<(() => Promise<void>) | null>(null);

  const meta = attachment.meta as
    | { width?: number; height?: number; thumbnail_key?: string }
    | undefined;
  // Reserving the right space stops the thread jumping as pictures arrive,
  // which on an inverted list also means it stops scrolling out from under a
  // thumb. 4/3 is the guess when the worker has not reported dimensions yet.
  const ratio = meta?.width && meta?.height ? meta.width / meta.height : 4 / 3;

  useEffect(() => {
    let cancelled = false;
    let retry: ReturnType<typeof setTimeout> | null = null;

    async function load() {
      const url = await attachmentUrl(attachment.id, 'thumbnail');
      if (cancelled) return;
      if (url) setSource(url);
      else setFailed(true);
    }

    // Exposed so the failure handler can ask for a fresh link without
    // duplicating the request, and reset when the attachment changes.
    reload.current = load;
    retried.current = false;

    void load();

    // The thumbnail is generated out of band, so the person who just sent a
    // picture asks before it exists and the server falls back to the full
    // original. Without this retry they keep the full-size download for the
    // life of the view — which on a phone is the difference that matters.
    if (!meta?.thumbnail_key) retry = setTimeout(() => void load(), 4000);

    return () => {
      cancelled = true;
      if (retry) clearTimeout(retry);
    };
  }, [attachment.id, meta?.thumbnail_key]);

  async function openFull() {
    const url = await attachmentUrl(attachment.id, 'original');
    if (!url) return;
    // Handed to the system rather than shown in an in-app viewer. There is no
    // image viewer in this app, and the gallery already does pinch, rotate and
    // share better than one written here would.
    const supported = await Linking.canOpenURL(url).catch(() => false);
    // Handing a file to the gallery or a PDF viewer leaves Tok-Tok for as
    // long as somebody looks at it, which is a real departure — but it is one
    // *we* started from a tap inside the app, so coming back to a lock screen
    // is the same surprise as the picker was.
    if (supported) {
      await aroundSystemUi(() => Linking.openURL(url), 'open-attachment').catch(
        () => undefined,
      );
    }
  }

  if (failed) {
    return (
      <Text style={[typeScale.caption, { color: theme.color.inkSoft, marginTop: 4 }]}>
        This picture is no longer available.
      </Text>
    );
  }

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={attachment.original_filename ?? 'Open picture'}
      onPress={() => void openFull()}
      style={{
        marginTop: 4,
        width: '100%',
        aspectRatio: ratio,
        borderRadius: theme.radius.md,
        overflow: 'hidden',
        backgroundColor: theme.color.ground,
      }}
    >
      {source ? (
        <Image
          source={{ uri: source }}
          style={{ width: '100%', height: '100%' }}
          resizeMode="cover"
          onError={() => {
            // An expired link, most likely. Ask for another before concluding
            // the picture is gone — once, or this handler re-arms itself.
            if (!retried.current && reload.current) {
              retried.current = true;
              setSource(null);
              void reload.current();
              return;
            }
            setFailed(true);
          }}
        />
      ) : (
        <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center' }}>
          <ActivityIndicator size="small" color={theme.color.inkSoft} />
        </View>
      )}
    </Pressable>
  );
}

// ---------------------------------------------------------------------------
// Documents
// ---------------------------------------------------------------------------
function DocumentCard({ attachment }: { attachment: Attachment }) {
  const theme = useTheme();
  const [busy, setBusy] = useState(false);

  async function open() {
    setBusy(true);
    const url = await attachmentUrl(attachment.id, 'original');
    setBusy(false);
    if (!url) return;
    const supported = await Linking.canOpenURL(url).catch(() => false);
    if (supported) {
      await aroundSystemUi(() => Linking.openURL(url), 'open-attachment').catch(
        () => undefined,
      );
    }
  }

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Open ${attachment.original_filename ?? 'attachment'}`}
      onPress={() => void open()}
      disabled={busy}
      style={{
        marginTop: 4,
        flexDirection: 'row',
        alignItems: 'center',
        gap: theme.space[3],
        paddingVertical: theme.space[2],
      }}
    >
      {/* A sheet with a corner turned down, drawn from two views. No icon font
          and no SVG dependency, same as the tab bar glyphs. */}
      <View
        style={{
          width: 34,
          height: 34,
          borderRadius: theme.radius.sm,
          backgroundColor: theme.color.accentWash,
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        <Text style={{ fontSize: 15, color: theme.color.accentInk }}>▤</Text>
      </View>

      <View style={{ flex: 1, gap: 1 }}>
        <Text numberOfLines={1} style={[typeScale.body, { color: theme.color.ink }]}>
          {attachment.original_filename ?? 'Attachment'}
        </Text>
        <Text style={[typeScale.caption, { color: theme.color.inkSoft, fontSize: 11 }]}>
          {busy ? 'Opening…' : formatBytes(attachment.size_bytes)}
        </Text>
      </View>
    </Pressable>
  );
}

// ---------------------------------------------------------------------------
// Voice notes
// ---------------------------------------------------------------------------
/**
 * A voice note, with the waveform its sender's phone measured.
 *
 * The bars are the real shape of what was said — `waveform_peaks` came from the
 * recorder's own metering. When there are none (an audio file somebody picked,
 * or a note recorded by a client that sent none) they fall back to a flat row,
 * which reads honestly as "there is sound here but no shape to show".
 *
 * The player is created lazily from a URL that does not exist until somebody
 * presses play, which is deliberate: a thread with twenty voice notes in it
 * would otherwise issue twenty presigned requests to render a screen nobody has
 * pressed anything on.
 */
function VoicePlayer({
  attachment,
  voice,
  mine,
}: {
  attachment: Attachment;
  voice?: VoiceNote | null;
  mine: boolean;
}) {
  const theme = useTheme();
  const [source, setSource] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const player = useAudioPlayer(source ? { uri: source } : null);
  const status = useAudioPlayerStatus(player);
  const wanted = useRef(false);

  useEffect(() => {
    // A player left alive holds the audio session, and the next recording the
    // person tries fails for no visible reason. `message-language.tsx` releases
    // for the same reason.
    return () => {
      try {
        player.remove();
      } catch {
        // Already gone. Nothing to do and nothing worth saying.
      }
    };
  }, [player]);

  // Play once the source has produced a player. The player for a new source
  // does not exist until the hook has re-run with it, so this cannot happen in
  // the handler.
  useEffect(() => {
    if (!source || !wanted.current) return;
    wanted.current = false;
    try {
      player.play();
    } catch {
      // Nothing to say: the controls stay where they were and a second press
      // tries again.
    }
  }, [source, player]);

  async function toggle() {
    if (status.playing) {
      player.pause();
      return;
    }

    if (!source) {
      setLoading(true);
      const url = await attachmentUrl(attachment.id, 'original');
      setLoading(false);
      if (!url) return;
      wanted.current = true;
      setSource(url);
      return;
    }

    // Finished, and pressed again: back to the start rather than sitting at the
    // end doing nothing.
    if (status.didJustFinish || status.currentTime >= status.duration) {
      await player.seekTo(0);
    }
    player.play();
  }

  const durationMs = voice?.duration_ms ?? 0;
  const peaks = voice?.waveform_peaks?.length ? bucketPeaks(voice.waveform_peaks, BARS) : null;
  const bars = peaks ?? Array.from({ length: BARS }, () => 0.35);

  // Progress from the player once it exists, so the fill follows real playback
  // rather than a timer that can drift away from it.
  const played = status.duration > 0 ? status.currentTime / status.duration : 0;

  // Counting down while playing, total when idle — the same choice the web
  // makes, and the thing somebody actually wants to know mid-note.
  const shown = status.playing ? durationMs * (1 - played) : durationMs;

  return (
    <View style={{ marginTop: 4, flexDirection: 'row', alignItems: 'center', gap: theme.space[3] }}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={status.playing ? 'Pause' : 'Play voice message'}
        onPress={() => void toggle()}
        hitSlop={8}
        style={({ pressed }) => ({
          width: 36,
          height: 36,
          borderRadius: 18,
          alignItems: 'center',
          justifyContent: 'center',
          backgroundColor: mine ? theme.color.accent : theme.color.accentWash,
          transform: [{ scale: pressed ? 0.94 : 1 }],
        })}
      >
        {loading ? (
          <ActivityIndicator size="small" color={mine ? '#FFFFFF' : theme.color.accentInk} />
        ) : (
          <Text
            style={{
              fontSize: 14,
              color: mine ? '#FFFFFF' : theme.color.accentInk,
              marginLeft: status.playing ? 0 : 2,
            }}
          >
            {status.playing ? '❚❚' : '▶'}
          </Text>
        )}
      </Pressable>

      <View style={{ flex: 1, gap: 2 }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 2, height: 28 }}>
          {bars.map((value, index) => (
            <View
              key={index}
              style={{
                flex: 1,
                // A floor, so a quiet passage is still a bar rather than a gap
                // in the waveform.
                height: Math.max(4, Math.min(28, value * 28)),
                borderRadius: 1.5,
                backgroundColor:
                  index / bars.length <= played
                    ? theme.color.accent
                    : mine
                      ? theme.color.inkSoft
                      : theme.color.rule,
              }}
            />
          ))}
        </View>
        <Text
          style={[
            typeScale.caption,
            { color: theme.color.inkSoft, fontSize: 10, fontVariant: ['tabular-nums'] },
          ]}
        >
          {formatDuration(shown)}
        </Text>
      </View>
    </View>
  );
}
