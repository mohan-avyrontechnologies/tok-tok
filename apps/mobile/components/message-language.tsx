/**
 * Reading a message that is not in your language, on a phone.
 *
 * The web app has had this since the translation endpoints existed; Android
 * had neither affordance, so a Telugu reader on the phone could see an English
 * message and do nothing about it. The endpoints were already there — this is
 * the half that was missing.
 *
 * Two deliberate differences from `apps/web/components/chat/message-language.tsx`:
 *
 * **It plays the audio itself.** The web version hands a URL to an `<audio>`
 * element and lets the browser do it. There is no such element here, so this
 * owns an `expo-audio` player and releases it on unmount — a screen left with
 * a live player holds the audio session, and the next recording the person
 * tries to make fails for no visible reason.
 *
 * **Nothing is translated eagerly.** Same as the web, and worth restating: a
 * translation is a model call per message per reader, and most people use it
 * occasionally. It waits to be asked.
 */
import { useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, Text, View } from 'react-native';
import { useAudioPlayer } from 'expo-audio';

import { api, errorMessage } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { useTheme, type as typeScale } from '@/lib/theme';

export function MessageLanguageActions({
  messageId,
  translation,
  onTranslated,
  onClear,
}: {
  messageId: string;
  /** The translation currently shown, or null when the original is. */
  translation: string | null;
  onTranslated: (text: string) => void;
  onClear: () => void;
}) {
  const theme = useTheme();
  const { user } = useAuth();
  const [busy, setBusy] = useState<'translate' | 'speak' | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [source, setSource] = useState<string | null>(null);

  // One player per bubble, created lazily by `source`. `useAudioPlayer` with a
  // null source builds an idle player, which is what lets this be a hook
  // rather than something imperatively constructed inside the handler.
  const player = useAudioPlayer(source ? { uri: source } : null);

  useEffect(() => {
    // Releasing matters more than it looks: a player left alive keeps the
    // audio session, and the next voice note the person records fails with
    // nothing on screen to explain why.
    return () => {
      try {
        player.remove();
      } catch {
        // Already gone. Nothing to do and nothing worth saying.
      }
    };
  }, [player]);

  /** The reader's own language, which is the whole point of both actions. */
  const language = user?.preferred_language ?? 'en-IN';

  async function translate() {
    if (busy) return;
    setBusy('translate');
    setNote(null);
    try {
      const result = await api.POST('/v1/messages/{message_id}/translate', {
        params: { path: { message_id: messageId } },
        body: { target_language: language },
      });
      if (result.error || !result.data) {
        setNote(errorMessage(result.error, 'Could not translate that.'));
        return;
      }
      if (!result.data.translated) {
        // Saying so beats showing an identical copy underneath the original.
        setNote('Already in your language');
        return;
      }
      onTranslated(result.data.text);
    } catch {
      setNote('Could not reach Tok-Tok.');
    } finally {
      setBusy(null);
    }
  }

  async function speak() {
    if (busy) return;
    setBusy('speak');
    setNote(null);
    try {
      const result = await api.POST('/v1/messages/{message_id}/speak', {
        params: { path: { message_id: messageId } },
        body: { target_language: language, translate_first: true },
      });
      if (result.error || !result.data) {
        setNote(errorMessage(result.error, 'Could not read that aloud.'));
        return;
      }
      if (!result.data.available || !result.data.url) {
        // The server says so explicitly rather than handing back a link to an
        // empty file — see `SpeechService.speak`. Repeating its honesty here.
        setNote('Reading aloud is not available yet');
        return;
      }
      setSource(result.data.url);
    } catch {
      setNote('Could not reach Tok-Tok.');
    } finally {
      setBusy(null);
    }
  }

  // Playing is deferred to an effect rather than done in the handler, because
  // the player for a new source does not exist until the hook has re-run with
  // it.
  useEffect(() => {
    if (!source) return;
    try {
      player.play();
    } catch {
      setNote('Could not play that.');
    }
  }, [source, player]);

  const label = (text: string, onPress: () => void, active: boolean) => (
    <Pressable hitSlop={8} onPress={onPress} disabled={busy !== null}>
      <Text
        style={[
          typeScale.caption,
          {
            fontSize: 11,
            color: active ? theme.color.accent : theme.color.inkSoft,
            opacity: busy !== null ? 0.5 : 1,
          },
        ]}
      >
        {text}
      </Text>
    </Pressable>
  );

  return (
    <View style={{ gap: 4, marginTop: 6 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: theme.space[3] }}>
        {translation
          ? label('Show original', onClear, true)
          : label('Translate', () => void translate(), false)}
        {label('Listen', () => void speak(), false)}
        {busy !== null && <ActivityIndicator size="small" color={theme.color.inkSoft} />}
      </View>

      {note && (
        <Text style={[typeScale.caption, { fontSize: 11, color: theme.color.inkSoft }]}>
          {note}
        </Text>
      )}
    </View>
  );
}
