/**
 * A group, and what you may do to it.
 *
 * ## Why a screen and not the web's side panel
 *
 * The web puts this in a 20rem column beside the open conversation, which works
 * because a browser has the width to show both at once. A phone does not, so
 * this is a pushed route: the thread's header takes you here and the back
 * gesture takes you home. That also makes every action here addressable —
 * `/(app)/group/<id>` — which is what lets the join deep link land somewhere
 * sensible after accepting an invite.
 *
 * ## Why it refetches instead of patching state
 *
 * Every mutation returns the updated `ConversationSummary`, and this screen
 * stores whatever came back. It does not merge, reorder or recompute anything:
 * a membership change rewrites roles, can hand ownership to somebody else, and
 * on the server writes a system message besides. Reproducing that arithmetic
 * here would be a second implementation of the group rules, which is exactly
 * what `lib/groups.ts` exists to avoid.
 *
 * The one exception is `remove_member`, which answers 204 with no body — there
 * is nothing to store, so that path reloads.
 *
 * ## What is deliberately absent
 *
 * Four endpoints exist on the server and have no control here: deleting the
 * group, transferring ownership, muting, and revoking an invite. None of them is
 * on the web either, so leaving them out is parity rather than a gap this screen
 * introduced — and shipping "delete this group" on Android first would make the
 * phone the only place a group can be destroyed, which is not where that should
 * debut. Listed rather than quietly omitted, so the next person knows the
 * capability is there and the decision was made.
 */
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Alert, Pressable, ScrollView, Share, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useLocalSearchParams, useRouter } from 'expo-router';
import * as Linking from 'expo-linking';

import { Avatar, Button, Field, Screen, Skeleton } from '@/components/ui';
import { api, errorMessage } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import type { ConversationSummary } from '@/lib/chat';
import {
  MAX_TITLE_LENGTH,
  canChangeRole,
  canManage,
  canRemove,
  roleLabel,
  roleOf,
  sortMembers,
  titleProblem,
  type Role,
} from '@/lib/groups';
import { useSocketEvent } from '@/lib/socket';
import { useTheme, type as typeScale } from '@/lib/theme';

/** How long an invite link lasts, matching the web's choice. */
const INVITE_HOURS = 168;

export default function GroupScreen() {
  const theme = useTheme();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { user } = useAuth();
  const { id } = useLocalSearchParams<{ id: string }>();

  const [conversation, setConversation] = useState<ConversationSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState('');
  const [addEmail, setAddEmail] = useState('');
  const [inviteCode, setInviteCode] = useState<string | null>(null);

  const viewerId = user?.id ?? '';

  const load = useCallback(async () => {
    if (!id) return;
    const { data, error: failed } = await api.GET('/v1/conversations/{conversation_id}', {
      params: { path: { conversation_id: id } },
    });
    if (failed || !data) {
      setError(errorMessage(failed, 'Could not load this group.'));
      setLoading(false);
      return;
    }
    const summary = data as ConversationSummary;
    setConversation(summary);
    setTitle(summary.title ?? '');
    setLoading(false);
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  // Somebody else's change to the same group. The system message is how every
  // membership change reaches the room, so it doubles as the signal that what
  // is on this screen is now stale.
  useSocketEvent('message:new', (payload) => {
    if (payload.conversation_id === id && payload.type === 'system') void load();
  });

  /** Store what a mutation returned, or report why it did not happen. */
  function applied(
    result: { data?: unknown; error?: unknown },
    fallback: string,
  ): ConversationSummary | null {
    if (result.error || !result.data) {
      setError(errorMessage(result.error, fallback));
      return null;
    }
    const summary = result.data as ConversationSummary;
    setConversation(summary);
    setError(null);
    return summary;
  }

  async function rename() {
    if (!conversation || busy) return;
    const problem = titleProblem(title);
    if (problem) {
      setError(problem);
      return;
    }
    const next = title.trim();
    if (next === conversation.title) return;

    setBusy(true);
    const result = await api.PATCH('/v1/groups/{conversation_id}', {
      params: { path: { conversation_id: conversation.id } },
      body: { title: next },
    });
    setBusy(false);
    applied(result, 'Could not rename the group.');
  }

  async function addByEmail() {
    if (!conversation || busy) return;
    const email = addEmail.trim().toLowerCase();
    if (!email) return;

    setBusy(true);
    setError(null);
    // The address has to become a user id first; there is no people search.
    const contact = await api.POST('/v1/contacts', { body: { email } });
    if (contact.error || !contact.data) {
      setBusy(false);
      setError(errorMessage(contact.error, `No Tok-Tok account uses ${email}.`));
      return;
    }
    const result = await api.POST('/v1/groups/{conversation_id}/members', {
      params: { path: { conversation_id: conversation.id } },
      body: { member_ids: [contact.data.user_id] },
    });
    setBusy(false);
    if (applied(result, 'Could not add them.')) setAddEmail('');
  }

  async function setRole(memberId: string, role: Role) {
    if (!conversation || busy) return;
    setBusy(true);
    const result = await api.PATCH('/v1/groups/{conversation_id}/members/{member_id}', {
      params: { path: { conversation_id: conversation.id, member_id: memberId } },
      body: { role },
    });
    setBusy(false);
    applied(result, 'Could not change that role.');
  }

  /**
   * Remove somebody, or leave.
   *
   * The confirmation is not optional for either. Removing somebody is visible to
   * the whole group through a system message, and leaving costs you the history
   * — the server drops your membership, so the conversation stops being yours to
   * read.
   */
  function confirmRemove(memberId: string, displayName: string) {
    if (!conversation) return;
    const leaving = memberId === viewerId;
    const amOwner = roleOf(conversation.members, viewerId) === 'owner';

    Alert.alert(
      leaving ? 'Leave this group?' : `Remove ${displayName}?`,
      leaving
        ? amOwner
          ? 'You will stop receiving these messages, and the group will be handed to somebody else.'
          : 'You will stop receiving these messages. You need a new invite to come back.'
        : 'Everybody in the group will see that you removed them.',
      [
        { text: 'Cancel', style: 'cancel' },
        {
          text: leaving ? 'Leave' : 'Remove',
          style: 'destructive',
          onPress: () => {
            void (async () => {
              setBusy(true);
              const { error: failed } = await api.DELETE(
                '/v1/groups/{conversation_id}/members/{member_id}',
                {
                  params: { path: { conversation_id: conversation.id, member_id: memberId } },
                },
              );
              setBusy(false);
              if (failed) {
                setError(
                  errorMessage(failed, leaving ? 'Could not leave.' : 'Could not remove them.'),
                );
                return;
              }
              if (leaving) {
                // Back to the list rather than to the thread: the conversation
                // is not ours to read any more, so returning there would show
                // an empty screen or a 404.
                router.replace('/(app)/chats');
                return;
              }
              // 204, so there is nothing to store.
              void load();
            })();
          },
        },
      ],
      { cancelable: true },
    );
  }

  /**
   * Make a link and hand it to the phone's share sheet.
   *
   * Sharing rather than copying, because an invite exists to be sent to
   * somebody, and the share sheet is where WhatsApp, SMS and mail already are.
   * There is no clipboard module in this app and adding a native dependency to
   * put a string on the clipboard would be a poor trade — the code is also
   * rendered as selectable text below, which covers copying by long-press.
   *
   * The link is built by `Linking.createURL` rather than assembled by hand, and
   * that is not fussiness. A custom scheme is ambiguous about its first path
   * segment — in `toktok://join/ABC` the `join` can be read as the *host*, which
   * would route to `/ABC` and find nothing — and Expo Go needs a `/--/` infix
   * that a production build must not have. `createURL` is the same library
   * expo-router parses incoming links with, so producing and consuming agree by
   * construction.
   *
   * The bare code goes in the message too: the link only works on a phone with
   * Tok-Tok installed, and the code is what somebody on the web pastes into
   * "Join by code".
   */
  async function createInvite() {
    if (!conversation || busy) return;
    setBusy(true);
    const result = await api.POST('/v1/groups/{conversation_id}/invites', {
      params: { path: { conversation_id: conversation.id } },
      body: { expires_in_hours: INVITE_HOURS },
    });
    setBusy(false);
    if (result.error || !result.data) {
      setError(errorMessage(result.error, 'Could not create an invite link.'));
      return;
    }
    const code = result.data.code;
    setInviteCode(code);
    setError(null);

    try {
      await Share.share({
        message: [
          `Join “${conversation.title ?? 'our group'}” on Tok-Tok:`,
          Linking.createURL(`/join/${code}`),
          '',
          `Or paste this code into Join by code: ${code}`,
        ].join('\n'),
      });
    } catch {
      // Dismissing the share sheet throws on some Android builds, and there is
      // nothing wrong when it does — the code is on screen either way.
    }
  }

  const myRole: Role = conversation ? roleOf(conversation.members, viewerId) : 'member';
  const manage = canManage(myRole);

  return (
    <Screen>
      <View
        style={{
          paddingTop: insets.top + theme.space[2],
          paddingBottom: theme.space[3],
          paddingHorizontal: theme.space[3],
          flexDirection: 'row',
          alignItems: 'center',
          gap: theme.space[2],
          backgroundColor: theme.color.surface,
          borderBottomWidth: 1,
          borderBottomColor: theme.color.ruleSoft,
        }}
      >
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Back"
          onPress={() => router.back()}
          hitSlop={12}
          style={{ width: 40, height: 40, alignItems: 'center', justifyContent: 'center' }}
        >
          <Text style={{ fontSize: 26, color: theme.color.accentInk, marginTop: -3 }}>‹</Text>
        </Pressable>
        <Text style={[typeScale.bodyMedium, { color: theme.color.ink, flex: 1 }]}>Group</Text>
      </View>

      {loading ? (
        <View style={{ padding: theme.space[5], gap: theme.space[4] }}>
          <Skeleton width="60%" height={16} />
          <Skeleton width="40%" height={13} />
          <Skeleton width="80%" height={13} />
        </View>
      ) : !conversation ? (
        <View style={{ padding: theme.space[5], gap: theme.space[4] }}>
          <Text style={[typeScale.body, { color: theme.color.inkSoft }]}>
            {error ?? 'This group is not available.'}
          </Text>
          <Button label="Back" variant="ghost" onPress={() => router.back()} />
        </View>
      ) : (
        <ScrollView
          contentContainerStyle={{
            padding: theme.space[5],
            paddingBottom: insets.bottom + theme.space[8],
            gap: theme.space[6],
          }}
          keyboardShouldPersistTaps="handled"
        >
          {error && (
            <Text
              accessibilityRole="alert"
              style={[typeScale.caption, { color: theme.color.danger }]}
            >
              {error}
            </Text>
          )}

          {/* Name. Editable only for those who may rename, and shown as plain
              text otherwise — a disabled input invites an attempt that cannot
              succeed. */}
          {manage ? (
            <View style={{ gap: theme.space[3] }}>
              <Field
                label="Name"
                value={title}
                onChangeText={setTitle}
                maxLength={MAX_TITLE_LENGTH + 1}
                returnKeyType="done"
                onSubmitEditing={() => void rename()}
              />
              <Button
                label="Save name"
                variant="ghost"
                onPress={() => void rename()}
                disabled={busy || title.trim() === (conversation.title ?? '')}
              />
            </View>
          ) : (
            <View style={{ gap: theme.space[1] }}>
              <Text style={[typeScale.label, { color: theme.color.inkMid }]}>Name</Text>
              <Text style={[typeScale.heading, { color: theme.color.ink }]}>
                {conversation.title ?? 'Group'}
              </Text>
            </View>
          )}

          {/* Members */}
          <View style={{ gap: theme.space[2] }}>
            <Text style={[typeScale.label, { color: theme.color.inkMid }]}>
              {conversation.members.length}{' '}
              {conversation.members.length === 1 ? 'member' : 'members'}
            </Text>

            {sortMembers(conversation.members).map((member) => {
              const isMe = member.user_id === viewerId;
              const badge = roleLabel(member.role);
              const mayRemove = canRemove(myRole, member, viewerId);
              const mayChangeRole = canChangeRole(myRole, member, viewerId);

              return (
                <View
                  key={member.user_id}
                  style={{
                    flexDirection: 'row',
                    alignItems: 'center',
                    gap: theme.space[3],
                    paddingVertical: theme.space[2],
                  }}
                >
                  <Avatar name={member.display_name} size={36} />
                  <View style={{ flex: 1, gap: 1 }}>
                    <Text numberOfLines={1} style={[typeScale.body, { color: theme.color.ink }]}>
                      {member.display_name}
                      {isMe && (
                        <Text style={{ color: theme.color.inkSoft }}> (you)</Text>
                      )}
                    </Text>
                    {badge && (
                      <Text
                        style={[
                          typeScale.caption,
                          { color: theme.color.inkSoft, fontSize: 11 },
                        ]}
                      >
                        {badge}
                      </Text>
                    )}
                  </View>

                  <View style={{ flexDirection: 'row', gap: theme.space[3] }}>
                    {mayChangeRole && (
                      <Pressable
                        hitSlop={8}
                        disabled={busy}
                        onPress={() =>
                          void setRole(member.user_id, member.role === 'admin' ? 'member' : 'admin')
                        }
                      >
                        <Text
                          style={[
                            typeScale.caption,
                            { color: theme.color.accentInk, opacity: busy ? 0.5 : 1 },
                          ]}
                        >
                          {member.role === 'admin' ? 'Demote' : 'Promote'}
                        </Text>
                      </Pressable>
                    )}
                    {mayRemove && (
                      <Pressable
                        hitSlop={8}
                        disabled={busy}
                        onPress={() => confirmRemove(member.user_id, member.display_name)}
                      >
                        <Text
                          style={[
                            typeScale.caption,
                            { color: theme.color.danger, opacity: busy ? 0.5 : 1 },
                          ]}
                        >
                          {isMe ? 'Leave' : 'Remove'}
                        </Text>
                      </Pressable>
                    )}
                  </View>
                </View>
              );
            })}
          </View>

          {manage && (
            <View
              style={{
                gap: theme.space[4],
                borderTopWidth: 1,
                borderTopColor: theme.color.ruleSoft,
                paddingTop: theme.space[5],
              }}
            >
              <Field
                label="Add someone"
                value={addEmail}
                onChangeText={setAddEmail}
                placeholder="their@email.com"
                autoCapitalize="none"
                autoCorrect={false}
                keyboardType="email-address"
                inputMode="email"
                returnKeyType="go"
                onSubmitEditing={() => void addByEmail()}
                hint="They need a Tok-Tok account already."
              />
              <Button
                label="Add to group"
                onPress={() => void addByEmail()}
                disabled={busy || addEmail.trim().length === 0}
              />

              <View style={{ gap: theme.space[2] }}>
                <Button
                  label="Create invite link"
                  variant="ghost"
                  onPress={() => void createInvite()}
                  disabled={busy}
                />
                {inviteCode && (
                  <View style={{ gap: theme.space[1] }}>
                    <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
                      Expires in 7 days. Long-press to copy:
                    </Text>
                    {/* Selectable is how a code gets copied without a clipboard
                        module. Monospace so an l and a 1 are distinguishable,
                        which matters for something typed by hand. */}
                    <Text
                      selectable
                      style={[
                        typeScale.caption,
                        {
                          color: theme.color.ink,
                          fontFamily: 'monospace',
                          backgroundColor: theme.color.ground,
                          borderRadius: theme.radius.sm,
                          paddingHorizontal: theme.space[3],
                          paddingVertical: theme.space[2],
                        },
                      ]}
                    >
                      {inviteCode}
                    </Text>
                  </View>
                )}
              </View>
            </View>
          )}

          {busy && <ActivityIndicator size="small" color={theme.color.inkSoft} />}
        </ScrollView>
      )}
    </Screen>
  );
}
