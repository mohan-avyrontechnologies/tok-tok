/**
 * Accepting an invite.
 *
 * Reached two ways, and it must not be able to tell them apart:
 *
 * - `toktok://join/<code>` tapped by somebody already signed in, which
 *   expo-router resolves straight to this route;
 * - the same link tapped by somebody signed out, who is sent to sign-in first
 *   and arrives here afterwards because `lib/pending-join.ts` held the code
 *   across that redirect.
 *
 * ## Why it joins on mount rather than asking first
 *
 * Tapping an invite link *is* the consent. A confirmation screen here would ask
 * the same question twice, and the person has no more information the second
 * time — the group's name is not knowable until the join succeeds, because
 * reading a conversation requires being in it. So this acts, then shows where
 * it landed.
 *
 * It is also safe to act on: joining a group is reversible from the group screen
 * in one tap, and the invite's own limits (expiry, use count) are enforced by the
 * server rather than by anything here.
 *
 * ## Why the ref guard
 *
 * React may mount an effect twice in development, and a second
 * `POST /v1/groups/join` would consume a second use of a capped invite. The
 * server is idempotent about membership — joining twice leaves you joined once —
 * but `uses` is incremented per request, so a max-uses invite would be burned
 * through at twice the rate.
 */
import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Text, View } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';

import { Button, Screen } from '@/components/ui';
import { api, errorMessage } from '@/lib/api';
import { useTheme, type as typeScale } from '@/lib/theme';

export default function JoinGroup() {
  const theme = useTheme();
  const router = useRouter();
  const { code } = useLocalSearchParams<{ code: string }>();

  const [error, setError] = useState<string | null>(null);
  const attempted = useRef(false);

  useEffect(() => {
    if (!code || attempted.current) return;
    attempted.current = true;

    void (async () => {
      try {
        const { data, error: failed } = await api.POST('/v1/groups/join', { body: { code } });
        if (failed || !data) {
          setError(errorMessage(failed, 'That invite link is not valid any more.'));
          return;
        }
        // `replace`, not `push`: the invite is spent and going "back" to a
        // screen whose only job was to redeem it would re-run nothing useful.
        router.replace(`/(app)/thread/${data.id}` as never);
      } catch {
        setError('Cannot reach Tok-Tok. Check your connection.');
      }
    })();
  }, [code, router]);

  return (
    <Screen>
      <View
        style={{
          flex: 1,
          alignItems: 'center',
          justifyContent: 'center',
          gap: theme.space[5],
          padding: theme.space[6],
        }}
      >
        {error ? (
          <>
            <Text
              style={[typeScale.heading, { color: theme.color.ink, textAlign: 'center' }]}
            >
              This invite did not work
            </Text>
            <Text
              style={[typeScale.body, { color: theme.color.inkSoft, textAlign: 'center' }]}
            >
              {error}
            </Text>
            {/* An invite can expire, be revoked, or run out of uses. All three
                need the same thing from the person: ask whoever sent it for a
                new one. */}
            <Text
              style={[typeScale.caption, { color: theme.color.inkSoft, textAlign: 'center' }]}
            >
              Ask whoever invited you for a new link.
            </Text>
            <Button label="Go to chats" onPress={() => router.replace('/(app)/chats')} />
          </>
        ) : (
          <>
            <ActivityIndicator size="large" color={theme.color.accent} />
            <Text style={[typeScale.body, { color: theme.color.inkSoft }]}>Joining the group…</Text>
          </>
        )}
      </View>
    </Screen>
  );
}
