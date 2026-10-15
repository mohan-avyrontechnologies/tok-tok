/**
 * Turning spoken announcements on, and choosing what they cover.
 *
 * Mirrors `apps/web/components/settings/announcements.tsx`. Two controls
 * because they answer two questions: the switch is "do I want this at
 * all", the list is "which kinds are worth interrupting me for". Six
 * switches and no master one would mean somebody turning the feature off
 * has to turn six things off and remember what they were to turn it back
 * on.
 *
 * The state that is easy to get wrong: "has not chosen" and "chose none"
 * are different, and the server stores them as null and `[]`. Null means
 * all of them, which is what a new account gets; `[]` means somebody
 * deliberately silenced every category. So null is shown as everything
 * ticked, and saving always sends a list — once this screen has been used,
 * a choice has been made, including the choice of none.
 */
import { useEffect, useState } from 'react';
import { Platform, Pressable, Switch, Text, View } from 'react-native';
import * as Notifications from 'expo-notifications';

import { ANNOUNCING, categoryLabel, clipName, type Category } from '@toktok/contracts';

import { Button } from '@/components/ui';
import * as speaker from '@/modules/announce-speaker';
import {
  announceProblemMessage,
  announceProblems,
  soundProblemMessage,
  soundProblems,
  VOLUME_CAVEAT,
  type ChannelState,
} from '@/lib/announce-health';
import { api, errorMessage, UNREACHABLE } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import {
  SPEECH_SPEED_LABELS,
  SPEECH_SPEEDS,
  type SpeechSpeed,
} from '@/lib/playback';
import { playback, savePlayback } from '@/lib/playback-store';
import { register } from '@/lib/push';
import { useTheme, type as typeScale } from '@/lib/theme';

export function AnnouncementSettings() {
  const theme = useTheme();
  const { user, updateUser } = useAuth();
  const language = user?.preferred_language ?? 'en-IN';

  const [enabled, setEnabled] = useState(user?.announce_enabled ?? true);
  const [chosen, setChosen] = useState<Set<Category>>(
    () => new Set((user?.announce_categories as Category[] | null) ?? ANNOUNCING),
  );
  /**
   * How fast an announcement is read, on this phone only.
   *
   * Saved the moment it is touched rather than on the Save button, because it
   * does not go to the server — it is a device preference like the app lock,
   * and batching it behind a button that submits the two server-backed
   * settings would make a local change look like it needs the network.
   */
  const [speed, setSpeed] = useState<SpeechSpeed>(() => playback().speechSpeed);
  const [aloud, setAloud] = useState<boolean>(() => playback().speakAloud);
  // Whether the switch is worth showing at all. A phone with no voice for any
  // of the three languages cannot read anything, and offering the choice
  // would be offering a switch whose only effect is to stop the clip.
  const [speaksAvailable] = useState(() => speaker.isAvailable());

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  /**
   * What the system says about actually being able to play one.
   *
   * Read here rather than assumed, because every link between this switch
   * and a sound fails silently: permission can be off, the channel can be
   * missing on an old build, and the person can have silenced it in system
   * settings. All three present as "the feature does not work".
   *
   * Re-read on focus is deliberately *not* done. Somebody who leaves to
   * change a setting comes back through the profile screen, which remounts
   * this; and polling the notification manager while a settings screen sits
   * open is work for nothing.
   */
  const [channel, setChannel] = useState<ChannelState | null | undefined>(undefined);
  const [permitted, setPermitted] = useState(true);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const permission = await Notifications.getPermissionsAsync();
        if (!cancelled) setPermitted(permission.granted);
        if (Platform.OS !== 'android') {
          if (!cancelled) setChannel(null);
          return;
        }
        // The channel an announcement for the commonest category arrives on.
        // One is enough: they are created together, in one loop, so either
        // all of them exist or none do.
        // `clipName`, not a template literal: this id is also what the
        // server puts in the push payload, and a fourth place spelling it by
        // hand is a fourth place to get it wrong.
        const found = await Notifications.getNotificationChannelAsync(
          clipName('meeting', language),
        );
        if (cancelled) return;
        setChannel(
          found ? { importance: found.importance, sound: found.sound ?? null } : null,
        );
      } catch {
        // The notification module is unavailable — Expo Go, or a build
        // without it. Nothing to report, and inventing a warning from a
        // failed read would be worse than staying quiet.
        if (!cancelled) setChannel(undefined);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [language]);

  // `undefined` means the check has not finished or could not run; only a
  // completed read is allowed to produce a warning.
  const problems =
    channel === undefined ? [] : announceProblems(enabled, permitted, channel);

  // What the system itself says — the volume, the ringer, Do Not Disturb.
  //
  // Read on every mount rather than once, because all three change outside
  // the app and change often: somebody presses the volume keys, or Do Not
  // Disturb comes on with a calendar event. A cached answer would be a
  // screen confidently reporting last week's phone.
  //
  // Null when the native module is absent, which is "unknown" and produces
  // no complaint — `VOLUME_CAVEAT` covers that case, as it always has.
  const [sound, setSound] = useState<ReturnType<typeof speaker.getSoundState>>(null);
  useEffect(() => {
    setSound(speaker.getSoundState());
  }, []);
  const systemProblems = enabled ? soundProblems(sound) : [];

  function toggle(category: Category) {
    setSaved(false);
    setChosen((current) => {
      const next = new Set(current);
      if (next.has(category)) next.delete(category);
      else next.add(category);
      return next;
    });
  }

  async function save() {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const { data, error: failure } = await api.PATCH('/v1/users/me', {
        body: {
          announce_enabled: enabled,
          // Always a list. Null is the server's word for "never chosen",
          // and pressing save is choosing — including choosing none.
          announce_categories: ANNOUNCING.filter((category) => chosen.has(category)),
        },
      });
      if (failure || !data) {
        setError(errorMessage(failure, 'That could not be saved.'));
        return;
      }
      updateUser({
        announce_enabled: data.announce_enabled,
        announce_categories: data.announce_categories,
      });
      setSaved(true);
    } catch {
      setError(UNREACHABLE);
    } finally {
      setBusy(false);
    }
  }

  return (
    <View style={{ gap: theme.space[3] }}>
      <Text style={[typeScale.title, { color: theme.color.ink }]}>Spoken announcements</Text>
      <Text style={[typeScale.caption, { color: theme.color.inkMid }]}>
        Work messages are read out by name. Personal messages are never announced.
      </Text>

      <View style={{ flexDirection: 'row', alignItems: 'center', gap: theme.space[3] }}>
        <Switch
          value={enabled}
          onValueChange={(next) => {
            setEnabled(next);
            setSaved(false);
          }}
          trackColor={{ true: theme.color.accent, false: theme.color.rule }}
          accessibilityLabel="Announce work messages"
        />
        <Text style={[typeScale.body, { color: theme.color.ink }]}>Announce work messages</Text>
      </View>

      {/* Why a switch that is on still produces silence.
          Only shown when announcements are on: warning somebody about a
          feature they have deliberately turned off is nagging. */}
      {problems.map((problem) => (
        <View
          key={problem}
          style={{
            backgroundColor: theme.color.accentWash,
            borderRadius: theme.radius.sm,
            padding: theme.space[3],
          }}
        >
          <Text style={[typeScale.caption, { color: theme.color.ink }]}>
            {announceProblemMessage(problem)}
          </Text>
        </View>
      ))}

      {/* The system's own readings, where this build can take them. Same
          treatment as the warnings above because they are the same kind of
          thing: a specific reason this will be silent, with a specific fix.
          The volume one is first deliberately — it is the likeliest cause
          and the one nobody thinks to check. */}
      {systemProblems.map((problem) => (
        <View
          key={problem}
          style={{
            backgroundColor: theme.color.accentWash,
            borderRadius: theme.radius.sm,
            padding: theme.space[3],
          }}
        >
          <Text style={[typeScale.caption, { color: theme.color.ink }]}>
            {soundProblemMessage(problem)}
          </Text>
        </View>
      ))}

      {/* Advice rather than a finding, and only where the finding cannot be
          had: a build without the native module genuinely cannot read the
          notification volume, so this says what to check instead of claiming
          to know. Suppressed once the readings are available, where keeping
          it would mean telling somebody to check a volume the screen has
          just reported on. */}
      {enabled && sound === null && (
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>{VOLUME_CAVEAT}</Text>
      )}

      {/* Reading the line aloud with the app closed, which is a trade and is
          off by default. The caption says what it costs, because the cost is
          invisible and lands as "announcements stopped working". */}
      {speaksAvailable && (
        <View style={{ gap: theme.space[2], opacity: enabled ? 1 : 0.5 }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: theme.space[3] }}>
            <Text style={[typeScale.body, { color: theme.color.ink, flex: 1 }]}>
              Say the whole line, with your name
            </Text>
            <Switch
              value={aloud}
              disabled={!enabled}
              onValueChange={(next) => {
                setAloud(next);
                void (async () => {
                  await savePlayback({ speakAloud: next });
                  // The server decides which channel to send on from what
                  // this device last reported, so the choice has to be
                  // reported before the next announcement rather than at the
                  // next launch.
                  await register();
                })();
              }}
            />
          </View>
          <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
            {aloud
              ? 'Tok-Tok reads the announcement itself, so it can say your name. Some phones — Samsung especially — stop apps running in the background, and when that happens the announcement is silent. Turn this off to go back to the recording, which the phone plays itself.'
              : 'Announcements play a short recording, which your phone plays itself and is the most reliable. It cannot say your name. Turn this on to have Tok-Tok read the whole line instead.'}
          </Text>
        </View>
      )}

      {/* Speed. On this phone, and only for the spoken line — see the
          caption, which says so, because the difference is otherwise
          invisible and would read as the setting not working. */}
      <View style={{ gap: theme.space[2], opacity: enabled ? 1 : 0.5 }}>
        <Text style={[typeScale.label, { color: theme.color.inkMid }]}>Speaking speed</Text>
        <View style={{ flexDirection: 'row', gap: theme.space[2] }}>
          {SPEECH_SPEEDS.map((option) => {
            const on = option === speed;
            return (
              <Pressable
                key={option}
                onPress={() => {
                  setSpeed(option);
                  void savePlayback({ speechSpeed: option });
                }}
                disabled={!enabled}
                accessibilityRole="radio"
                accessibilityState={{ selected: on, disabled: !enabled }}
                accessibilityLabel={`${SPEECH_SPEED_LABELS[option]} speaking speed`}
                hitSlop={6}
                style={{
                  flex: 1,
                  paddingVertical: theme.space[2],
                  borderRadius: theme.radius.sm,
                  borderWidth: 1.5,
                  borderColor: on ? theme.color.accent : theme.color.rule,
                  backgroundColor: on ? theme.color.accentWash : 'transparent',
                  alignItems: 'center',
                }}
              >
                <Text
                  style={[
                    typeScale.body,
                    { color: on ? theme.color.accent : theme.color.ink },
                  ]}
                >
                  {SPEECH_SPEED_LABELS[option]}
                </Text>
              </Pressable>
            );
          })}
        </View>
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
          Applies with Tok-Tok open. With the app closed the announcement is a recording, which
          is always read slowly.
        </Text>
      </View>

      <View style={{ gap: theme.space[2], opacity: enabled ? 1 : 0.5 }}>
        <Text style={[typeScale.label, { color: theme.color.inkMid }]}>Announce these</Text>
        {ANNOUNCING.map((category) => {
          const on = chosen.has(category);
          return (
            <Pressable
              key={category}
              onPress={() => toggle(category)}
              disabled={!enabled}
              accessibilityRole="checkbox"
              accessibilityState={{ checked: on, disabled: !enabled }}
              accessibilityLabel={categoryLabel(category, language)}
              hitSlop={6}
              style={{ flexDirection: 'row', alignItems: 'center', gap: theme.space[3] }}
            >
              {/* A box drawn from Views, like every other glyph in this app
                  — there is no icon set, and the tab bar builds its own the
                  same way. */}
              <View
                style={{
                  width: 20,
                  height: 20,
                  borderRadius: theme.radius.sm,
                  borderWidth: 1.5,
                  borderColor: on ? theme.color.accent : theme.color.rule,
                  backgroundColor: on ? theme.color.accent : 'transparent',
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
              >
                {on && (
                  <View
                    style={{
                      width: 8,
                      height: 8,
                      borderRadius: 2,
                      backgroundColor: theme.scheme === 'dark' ? theme.color.ground : '#FFFFFF',
                    }}
                  />
                )}
              </View>
              <Text style={[typeScale.body, { color: theme.color.ink }]}>
                {categoryLabel(category, language)}
              </Text>
            </Pressable>
          );
        })}
      </View>

      {enabled && chosen.size === 0 ? (
        // Said rather than prevented. Turning every category off is a
        // legitimate way to go quiet while leaving the switch on, and a
        // screen that silently refused to save it would be worse.
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
          Nothing is ticked, so nothing will be announced.
        </Text>
      ) : null}

      {error ? (
        <Text
          accessibilityRole="alert"
          style={[typeScale.caption, { color: theme.color.danger }]}
        >
          {error}
        </Text>
      ) : null}

      <Button label={saved ? 'Saved' : 'Save'} onPress={() => void save()} loading={busy} />

      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
        Announcements use the notification sound, so Do Not Disturb and your notification volume
        apply. With Tok-Tok open the message is spoken with your name in it; with the app closed
        it is a recording, which cannot name anybody.
      </Text>
    </View>
  );
}
