/**
 * Meetings and calls, on a phone.
 *
 * One section rather than two: they are one object — audio, then a
 * transcript, then what was agreed — and only the provenance differs. A
 * filter says that better than a second screen that drifts out of step.
 *
 * Two states in one screen, like Documents: the list, and one recording
 * opened. Opening is state rather than a route because coming back to the
 * list is the common move.
 *
 * While recording, the controls stay pinned above the list rather than
 * hiding behind a sheet. Somebody recording a meeting puts the phone down
 * and picks it up twenty minutes later, and the first thing they need to
 * see is that it is still going and how long it has been.
 *
 * Calls have no recorder here and never will: Android gives no app the
 * cellular call audio. They arrive instead through the share sheet, from a
 * recording the phone's own dialer made — see `import-call.tsx`.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, RefreshControl, ScrollView, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useFocusEffect } from 'expo-router';
import { useAudioPlayer } from 'expo-audio';
import * as Speech from 'expo-speech';

import {
  LANGUAGES as LANGUAGE_CHOICES,
  languageLabel,
  normaliseLanguage,
  sameLanguage,
} from '@toktok/contracts';

import { Roster } from '@/components/obligations/obligation-list';
import { SpeakerSheet, type SpeakerChoice } from '@/components/recording/speaker-sheet';
import { Button, EmptyState, Screen } from '@/components/ui';
import { api } from '@/lib/api';
import { callCaptureState, type CallCaptureState } from '@/lib/call-capture';
import { useObligationsUi, type ObligationDetail } from '@/lib/obligations';
import {
  formatDuration,
  speakerName,
  speakersIn,
  useRecordings,
  type Recording,
  type Speaker,
} from '@/lib/recordings';
import { useTheme, type as typeScale } from '@/lib/theme';
import { useAuth } from '@/lib/auth';

const FILTERS = ['All', 'Meetings', 'Calls'] as const;
type Filter = (typeof FILTERS)[number];

/**
 * What the transcript and the summary come back in, which need not be what
 * was spoken.
 *
 * From the shared list rather than a copy, and labelled in each language's
 * own script. "Telugu" is no use to somebody looking for తెలుగు, which is
 * exactly who this control is for.
 */
const LANGUAGES = LANGUAGE_CHOICES.map((choice) => ({
  code: choice.tag,
  label: choice.nativeName,
}));

export default function RecordingsScreen() {
  const theme = useTheme();
  const insets = useSafeAreaInsets();
  const flow = useRecordings();

  const [filter, setFilter] = useState<Filter>('All');
  // The language this person chose, not English.
  //
  // It defaulted to 'en-IN' for everybody, so a Telugu speaker's meetings
  // came back in English however their profile was set — the setting existed
  // and this screen ignored it. `default_recording_language` is the explicit
  // "recordings specifically" preference when they have set one; otherwise
  // the language they read the app in is the better guess by far.
  const { user } = useAuth();
  const [language, setLanguage] = useState<string>(() =>
    normaliseLanguage(user?.default_recording_language ?? user?.preferred_language),
  );
  const [open, setOpen] = useState<Recording | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  // On focus rather than on mount. A call imported from the share sheet is
  // created by the import screen's own copy of this hook, so this list only
  // learns about it by asking — and `router.replace` back to a screen that was
  // already mounted runs no mount effect. Refreshing on focus also picks up
  // anything that finished transcribing while the person was elsewhere.
  useFocusEffect(
    useCallback(() => {
      void flow.refresh();
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []),
  );

  const show = useCallback(
    async (id: string) => {
      const full = await flow.open(id);
      if (full) setOpen(full);
    },
    [flow],
  );

  const onRefresh = useCallback(async () => {
    setRefreshing(true);
    await flow.refresh();
    setRefreshing(false);
  }, [flow]);

  if (open) {
    return (
      <Detail
        recording={open}
        flow={flow}
        onBack={() => setOpen(null)}
        onReload={() => void show(open.id)}
      />
    );
  }

  const visible = flow.recordings.filter((recording) =>
    filter === 'All'
      ? true
      : filter === 'Meetings'
        ? recording.kind === 'meeting'
        : recording.kind === 'call',
  );

  return (
    <Screen>
      <ScrollView
        contentContainerStyle={{
          padding: theme.space[4],
          paddingTop: insets.top + theme.space[3],
          paddingBottom: theme.space[6],
          gap: theme.space[3],
        }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} />}
      >
        <Text style={[typeScale.display, { color: theme.color.ink }]}>Recordings</Text>

        {filter !== 'Calls' ? (
          <Recorder flow={flow} language={language} onLanguage={setLanguage} />
        ) : (
          <CallRecorder flow={flow} language={language} />
        )}

        <View style={{ flexDirection: 'row', gap: theme.space[2] }}>
          {FILTERS.map((option) => {
            const selected = filter === option;
            return (
              <Pressable
                key={option}
                onPress={() => setFilter(option)}
                accessibilityRole="button"
                accessibilityState={{ selected }}
                style={{
                  borderWidth: 1,
                  borderColor: selected ? theme.color.accent : theme.color.rule,
                  backgroundColor: selected ? theme.color.accentWash : 'transparent',
                  borderRadius: 999,
                  paddingVertical: theme.space[2],
                  paddingHorizontal: theme.space[4],
                }}
              >
                <Text
                  style={[
                    typeScale.label,
                    { color: selected ? theme.color.accent : theme.color.inkSoft },
                  ]}
                >
                  {option}
                </Text>
              </Pressable>
            );
          })}
        </View>

        {flow.error && (
          <Text style={[typeScale.label, { color: theme.color.danger }]}>{flow.error}</Text>
        )}

        {filter === 'Calls' && visible.length === 0 ? (
          <View style={{ minHeight: 300 }}>
            <EmptyState
              title="No calls yet"
              detail="Record a call directly where your phone allows it, or share a recording your dialer made — either way it comes back with a transcript, the speakers told apart, a summary and any action items."
            />
          </View>
        ) : flow.loading ? (
          <ActivityIndicator color={theme.color.accent} />
        ) : visible.length === 0 ? (
          <View style={{ minHeight: 300 }}>
            <EmptyState
              title="No recordings yet"
              detail="Record a meeting and it comes back with a transcript, a summary, the important points and any action items — in the language you choose."
            />
          </View>
        ) : (
          visible.map((recording) => (
            <Pressable
              key={recording.id}
              onPress={() => void show(recording.id)}
              onLongPress={() => void flow.remove(recording.id)}
              style={{
                padding: theme.space[4],
                borderRadius: theme.radius.lg,
                borderWidth: 1,
                borderColor: theme.color.rule,
                backgroundColor: theme.color.surface,
                gap: theme.space[1],
              }}
            >
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: theme.space[2] }}>
                <Text
                  numberOfLines={1}
                  style={[typeScale.label, { color: theme.color.ink, flex: 1 }]}
                >
                  {recording.title}
                </Text>
                <StatusPill recording={recording} />
              </View>
              <Text numberOfLines={2} style={[typeScale.caption, { color: theme.color.inkSoft }]}>
                {recording.status === 'ready'
                  ? (recording.summary ?? 'Transcribed.')
                  : recording.status === 'failed'
                    ? (recording.error ?? 'Could not be read.')
                    : 'Being read…'}
              </Text>
              <Text style={[typeScale.caption, { color: theme.color.inkSoft, fontSize: 10 }]}>
                {[
                  recording.duration_ms ? formatDuration(recording.duration_ms) : null,
                  new Date(recording.created_at).toLocaleDateString(),
                ]
                  .filter(Boolean)
                  .join(' · ')}
              </Text>
            </Pressable>
          ))
        )}
      </ScrollView>
    </Screen>
  );
}

function StatusPill({ recording }: { recording: Recording }) {
  const theme = useTheme();
  if (recording.status === 'ready') return null;

  const failed = recording.status === 'failed';
  const label = failed ? 'Failed' : recording.status === 'pending' ? 'Not uploaded' : 'Reading…';

  return (
    <Text
      style={[
        typeScale.caption,
        {
          fontSize: 10,
          fontWeight: '600',
          color: failed ? theme.color.danger : theme.color.accent,
          backgroundColor: failed ? theme.color.dangerWash : theme.color.accentWash,
          paddingHorizontal: theme.space[2],
          paddingVertical: 2,
          borderRadius: 999,
          overflow: 'hidden',
        },
      ]}
    >
      {label}
    </Text>
  );
}

/**
 * Recording the call this phone is on.
 *
 * Shown in place of the meeting recorder on the Calls tab, and it is a
 * different control rather than the same one relabelled because it records a
 * different thing: the telephony stream, both directions, with no microphone
 * underneath it.
 *
 * On almost every phone it will say it cannot. `CAPTURE_AUDIO_OUTPUT` is
 * granted only to apps built into the system image, so the honest thing is to
 * say that plainly and point at the share route, rather than offer a button
 * that fails when pressed. The capability is re-read whenever the screen
 * appears, because "you are not on a call" stops being true.
 */
function CallRecorder({
  flow,
  language,
}: {
  flow: ReturnType<typeof useRecordings>;
  language: string;
}) {
  const theme = useTheme();
  const [state, setState] = useState<CallCaptureState>(() => callCaptureState());

  // Re-asked on focus and on a slow tick: the answer changes the moment a
  // call starts or ends, and nothing notifies a React screen about that.
  useFocusEffect(
    useCallback(() => {
      setState(callCaptureState());
      const timer = setInterval(() => setState(callCaptureState()), 3000);
      return () => clearInterval(timer);
    }, []),
  );

  // Kept in a ref the hook can read when the call ends on its own, which is
  // how a call recording usually finishes.
  useEffect(() => {
    flow.callLanguage.current = language;
  }, [flow.callLanguage, language]);

  if (flow.stage === 'saving') {
    return <Button label="Saving…" onPress={() => {}} disabled />;
  }

  if (flow.stage === 'recording') {
    return (
      <View
        style={{
          gap: theme.space[3],
          padding: theme.space[4],
          borderRadius: theme.radius.lg,
          borderWidth: 1,
          borderColor: theme.color.danger,
          backgroundColor: theme.color.dangerWash,
        }}
      >
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: theme.space[2] }}>
          <View
            style={{ width: 10, height: 10, borderRadius: 5, backgroundColor: theme.color.danger }}
          />
          <Text style={[typeScale.title, { color: theme.color.ink }]}>
            {formatDuration(flow.elapsedMs)}
          </Text>
          <Text style={[typeScale.caption, { color: theme.color.inkMid, flex: 1 }]}>
            Recording the call. Stops on its own when the call ends.
          </Text>
        </View>
        <Button label="Stop" onPress={() => void flow.stopCall(language)} />
      </View>
    );
  }

  return (
    <View style={{ gap: theme.space[2] }}>
      {state.offer && (
        <Button
          label="Record this call"
          disabled={!state.enabled}
          onPress={() => void flow.startCall()}
        />
      )}
      {state.explanation && (
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
          {state.explanation}
        </Text>
      )}
    </View>
  );
}

function Recorder({
  flow,
  language,
  onLanguage,
}: {
  flow: ReturnType<typeof useRecordings>;
  language: string;
  onLanguage: (code: string) => void;
}) {
  const theme = useTheme();

  if (flow.stage === 'saving') {
    return <Button label="Saving…" onPress={() => {}} disabled />;
  }

  if (flow.stage === 'recording') {
    return (
      <View
        style={{
          gap: theme.space[3],
          padding: theme.space[4],
          borderRadius: theme.radius.lg,
          borderWidth: 1,
          borderColor: theme.color.danger,
          backgroundColor: theme.color.dangerWash,
        }}
      >
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: theme.space[2] }}>
          <View
            style={{ width: 10, height: 10, borderRadius: 5, backgroundColor: theme.color.danger }}
          />
          <Text style={[typeScale.title, { color: theme.color.ink }]}>
            {formatDuration(flow.elapsedMs)}
          </Text>
          <Text style={[typeScale.caption, { color: theme.color.inkMid, flex: 1 }]}>
            {flow.notice ? 'Recording. Keep the app open.' : 'Recording. You can lock the screen.'}
          </Text>
        </View>
        {/* A caveat, not a failure, so it is not painted in the danger colour
            the card already uses for the recording indicator. */}
        {flow.notice && (
          <Text style={[typeScale.caption, { color: theme.color.inkMid }]}>{flow.notice}</Text>
        )}
        <View style={{ flexDirection: 'row', gap: theme.space[2] }}>
          <Button label="Stop" onPress={() => void flow.stop(language)} style={{ flex: 1 }} />
          <Button label="Discard" variant="ghost" onPress={() => flow.cancel()} />
        </View>
      </View>
    );
  }

  return (
    <View style={{ gap: theme.space[2] }}>
      <View style={{ flexDirection: 'row', gap: theme.space[2] }}>
        {LANGUAGES.map((option) => {
          const selected = option.code === language;
          return (
            <Pressable
              key={option.code}
              onPress={() => onLanguage(option.code)}
              accessibilityRole="button"
              accessibilityState={{ selected }}
              style={{
                borderWidth: 1,
                borderColor: selected ? theme.color.accent : theme.color.rule,
                backgroundColor: selected ? theme.color.accentWash : 'transparent',
                borderRadius: 999,
                paddingVertical: theme.space[1],
                paddingHorizontal: theme.space[3],
              }}
            >
              <Text
                style={[
                  typeScale.caption,
                  { color: selected ? theme.color.accent : theme.color.inkSoft },
                ]}
              >
                {option.label}
              </Text>
            </Pressable>
          );
        })}
      </View>
      <Button label="Record a meeting" onPress={() => void flow.start()} />
      {/* Said before, not after. Android lets exactly one ordinary app hold
          the microphone, so starting a recording during a Zoom or Meet call
          takes it *from* that call — and the other participants simply stop
          hearing this person, with nothing on either screen to say why.
          Recording the room instead is the honest alternative and is what
          this sentence is steering somebody towards. */}
      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
        Records the room. If you are on a call, recording here takes the
        microphone from it — put the call on speaker instead.
      </Text>
    </View>
  );
}

function Detail({
  recording,
  flow,
  onBack,
  onReload,
}: {
  recording: Recording;
  flow: ReturnType<typeof useRecordings>;
  onBack: () => void;
  onReload: () => void;
}) {
  const theme = useTheme();
  const insets = useSafeAreaInsets();
  const { user } = useAuth();
  const [audio, setAudio] = useState<string | null>(null);
  // `useAudioPlayer` wants a source at construction; an empty string means
  // "nothing loaded yet" and it is replaced once the link comes back.
  const player = useAudioPlayer(audio ?? undefined);
  const [playing, setPlaying] = useState(false);
  const [retrying, setRetrying] = useState(false);
  // Which voice the person is naming, and what happened last time they did.
  const [naming, setNaming] = useState<string | null>(null);
  const [savingVoice, setSavingVoice] = useState(false);
  const [voiceNote, setVoiceNote] = useState<string | null>(null);
  // Bumped when the voices change, to make the tracked roster read itself
  // again. It fetches by recording id, which does not change when the tasks
  // underneath it change hands — so without this the roster below would go
  // on showing the owners the map just corrected, on the same screen that
  // had announced the correction.
  const [rosterEpoch, setRosterEpoch] = useState(0);

  const speakers: Record<string, Speaker> = recording.speakers ?? {};

  /**
   * Save one voice, and say what it did to the tasks.
   *
   * The whole map goes up — the server treats an absent label as a cleared
   * one — so this merges the one answer into what is already there rather
   * than sending it alone.
   *
   * The note afterwards is the point of the response carrying counts. This
   * request quietly changes who things belong to, and a screen that
   * rearranged a roster without saying why is exactly the kind of thing
   * nobody trusts twice. It says so, including the awkward half: a task
   * somebody has already accepted keeps its owner, on purpose.
   */
  const nameVoice = useCallback(
    async (label: string, choice: SpeakerChoice) => {
      const next: Record<string, { user_id?: string | null; name?: string | null }> = {};
      for (const [key, voice] of Object.entries(speakers)) {
        next[key] = { user_id: voice.user_id ?? null, name: voice.name ?? null };
      }
      if (choice) next[label] = choice;
      else delete next[label];

      setSavingVoice(true);
      setVoiceNote(null);
      const result = await flow.setSpeakers(recording.id, next);
      setSavingVoice(false);
      setNaming(null);
      if (!result) return;

      const moved = result.moved.length;
      const kept = result.left_alone;
      setVoiceNote(
        moved === 0 && kept === 0
          ? null
          : [
              moved ? `${moved === 1 ? '1 task' : `${moved} tasks`} moved.` : null,
              kept
                ? `${kept === 1 ? '1 task' : `${kept} tasks`} stayed with you — already confirmed.`
                : null,
            ]
              .filter(Boolean)
              .join(' '),
      );
      setRosterEpoch((value) => value + 1);
      onReload();
    },
    [flow, onReload, recording.id, speakers],
  );

  // Which language the written half is shown in. Starts as the one it was
  // read in, which always exists and never needs fetching — then moves to
  // this person's own language a moment later, see below.
  const [shown, setShown] = useState(recording.language);
  const [translating, setTranslating] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [voices, setVoices] = useState<string[]>([]);

  // Which languages this phone can actually speak. Asked once: the answer is
  // a property of the device, not of the recording.
  useEffect(() => {
    void Speech.getAvailableVoicesAsync()
      .then((list) => setVoices(list.map((v) => v.language)))
      .catch(() => setVoices([]));
  }, []);

  /**
   * The reading as it should appear now.
   *
   * Falls back to the original whenever a translation has not arrived, so
   * switching language replaces the words rather than briefly emptying the
   * screen.
   */
  /**
   * The language this recording actually is, as far as anything on screen is
   * concerned.
   *
   * `spoken_language` when it is known, and the chip it was read under when
   * it is not. Everything below measures against *this* rather than against
   * `recording.language`, which is only ever a statement about the summary.
   *
   * Getting that wrong produced both halves of the bug: an English reading
   * left the Telugu action items alone because "en-IN is already English",
   * and a Telugu reading offered to show "what was actually said in తెలుగు"
   * above a Telugu transcript it had round-tripped through Telugu.
   */
  const original = recording.spoken_language ?? recording.language;

  const reading = useMemo(() => {
    const translated = recording.translations?.[shown];
    return {
      summary: translated?.summary ?? recording.summary ?? '',
      key_points: translated?.key_points ?? recording.key_points ?? [],
      action_items: translated?.action_items ?? recording.action_items ?? [],
      // The transcript follows the reader's language too, which it did not
      // used to. Falls back to the spoken words whenever there is no
      // translation — not yet fetched, or too long to translate — which is
      // the behaviour that used to be the only behaviour.
      segments: translated?.segments ?? recording.segments ?? [],
      // Keyed by obligation id, for the roster below. Empty when this
      // language has not been fetched, which the roster reads as "show the
      // words the row holds".
      tasks: translated?.tasks ?? {},
    };
  }, [recording, shown]);

  // Whether the transcript on screen is a rendering rather than the words
  // that were spoken. Drives the toggle, and is false when `shown` is the
  // language it was recorded in, so the control never offers to show the
  // original of the original.
  // Showing the original is only an option when what is on screen is not it.
  // Measured against the spoken language, so a bundle that should never have
  // existed — a translation into the language it was spoken in — cannot make
  // this true.
  const transcriptIsTranslated =
    !sameLanguage(shown, original) && Boolean(recording.translations?.[shown]?.segments);
  const [spokenTranscript, setSpokenTranscript] = useState(false);
  const segments =
    spokenTranscript || !transcriptIsTranslated ? (recording.segments ?? []) : reading.segments;
  // The voices to offer, from the spoken transcript rather than whatever is
  // on screen: a translation carries the original labels, and which people
  // were in the room does not change with the language it is read in.
  const voiceLabels = speakersIn(recording.segments);

  const hasVoice = voices.some((tag) => tag.split('-')[0] === shown.split('-')[0]);

  const chooseLanguage = useCallback(
    async (tag: string) => {
      setShown(tag);
      if (recording.translations?.[tag]) return;

      // Asking for the language the summary is already written in is usually
      // nothing to do — unless the conversation was not in that language.
      //
      // Which happens, and is the bug this handles: somebody records a
      // Telugu conversation with the English chip selected. The summary comes
      // back in English because that is what the chip asked for, the
      // transcript comes back in Telugu because that is what was said, and
      // this used to return early on `tag === recording.language` — so the
      // one thing on the screen the reader could not read was the one thing
      // nothing would translate.
      //
      // `spoken_language` is null for recordings read before it was asked
      // about, and null means unknown rather than "the same". Unknown does
      // not spend a model call on a transcript that is probably already
      // right; re-reading the recording is the way to find out, and the
      // button for that is below.
      // Nothing to fetch when the chip is the language it was spoken in: the
      // recording already is that, and asking would round-trip it through
      // itself.
      if (sameLanguage(tag, original)) return;

      // And that is the only shortcut left.
      //
      // There used to be a second one — skip the request when the chip
      // matched `recording.language` — and it was wrong for the reason this
      // screen keeps relearning: `recording.language` is the chip somebody
      // picked before they started talking, not a fact about what came back.
      // A Telugu conversation under the English chip produced a *Hindi*
      // summary, stored as English because the chip said so, and this client
      // then refused to fetch an English rendering of it because it believed
      // it already had one. Switching chips changed nothing on screen, under
      // any chip.
      //
      // The server can tell, because it checks the script the text is
      // actually written in, so the decision belongs there. Asking when
      // there is nothing to do costs one request that returns the recording
      // unchanged. Not asking cost a screen in a language the reader could
      // not read, with no way out of it.
      setTranslating(true);
      await flow.translate(recording.id, tag);
      setTranslating(false);
    },
    [flow, original, recording.id, recording.translations],
  );

  /**
   * Show the reading in this person's language, not the one it was read in.
   *
   * The transcript stays in the words that were spoken — that is what a
   * transcript is for, and a translated one is a different document. The
   * *reading* is different: the summary, the key points and the action items
   * are Tok-Tok explaining the meeting, and an explanation belongs in the
   * language the person chose to read the app in.
   *
   * This is for recordings made before that was true. A new one is already
   * read in their language, because the picker defaults to it now. An old one
   * was read in English for everybody, so without this a Telugu speaker opens
   * their own archive and finds all of it in English with no sign that
   * anything else is available.
   *
   * Deliberately after the first render rather than as the initial state. The
   * original always exists and needs no fetching, so the screen draws at once
   * and the words are replaced when the translation lands — rather than
   * claiming Telugu is selected while showing English, or showing nothing
   * while a model is called.
   *
   * Runs once per recording. `chooseLanguage` is a no-op when the translation
   * is already on the row, and the row is the cache, so reopening is free.
   */
  const followedProfile = useRef(false);
  useEffect(() => {
    if (followedProfile.current) return;
    const mine = normaliseLanguage(user?.default_recording_language ?? user?.preferred_language);
    // Nothing to fetch when their language is the one it was spoken in.
    if (sameLanguage(mine, original)) return;
    if (!recording.spoken_language && sameLanguage(mine, recording.language)) return;
    followedProfile.current = true;
    void chooseLanguage(mine);
  }, [chooseLanguage, original, recording.language, recording.spoken_language, user]);


  /**
   * Read it aloud with the voices the phone already has.
   *
   * On-device, so no vendor and no cost — and the limit that comes with that
   * is honest rather than hidden: which languages exist is the handset's
   * business. A phone with no Telugu voice says so instead of reading Telugu
   * words in an English accent, which is worse than silence.
   */
  const speak = useCallback(() => {
    if (speaking) {
      void Speech.stop();
      setSpeaking(false);
      return;
    }
    const text = [reading.summary, ...reading.key_points].filter(Boolean).join('. ');
    if (!text) return;
    setSpeaking(true);
    Speech.speak(text, {
      language: shown,
      onDone: () => setSpeaking(false),
      onStopped: () => setSpeaking(false),
      onError: () => setSpeaking(false),
    });
  }, [reading, shown, speaking]);

  // Nothing should keep talking after the screen it belongs to is gone.
  useEffect(() => () => void Speech.stop(), []);

  useEffect(() => {
    void flow.playbackUrl(recording.id).then(setAudio);
  }, [flow, recording.id]);

  // A recording opened while still being read should finish in front of the
  // person watching it, rather than needing them to leave and come back.
  useEffect(() => {
    if (recording.status !== 'transcribing') return;
    const timer = setInterval(onReload, 4000);
    return () => clearInterval(timer);
  }, [recording.status, onReload]);

  const toggle = useCallback(() => {
    if (!audio) return;
    if (playing) {
      player.pause();
      setPlaying(false);
    } else {
      player.play();
      setPlaying(true);
    }
  }, [audio, playing, player]);

  return (
    <Screen>
      <ScrollView
        contentContainerStyle={{
          padding: theme.space[4],
          paddingTop: insets.top + theme.space[3],
          paddingBottom: theme.space[6],
          gap: theme.space[4],
        }}
      >
        <Pressable onPress={onBack} hitSlop={12}>
          <Text style={[typeScale.label, { color: theme.color.accent }]}>‹ All recordings</Text>
        </Pressable>

        <Text style={[typeScale.title, { color: theme.color.ink }]}>{recording.title}</Text>
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
          {[
            recording.duration_ms ? formatDuration(recording.duration_ms) : null,
            new Date(recording.created_at).toLocaleString(),
          ]
            .filter(Boolean)
            .join(' · ')}
        </Text>

        {audio && (
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: theme.space[3] }}>
            <Button label={playing ? 'Pause' : 'Play recording'} variant="ghost" onPress={toggle} />
            {/* The length measured when it was recorded, which is the one
                number here that is always right — a container's own clock can
                be absent or wrong, and this one was counted by us. */}
            {recording.duration_ms ? (
              <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
                {formatDuration(recording.duration_ms)}
              </Text>
            ) : null}
          </View>
        )}

        {recording.status === 'transcribing' && (
          <View
            style={{
              padding: theme.space[3],
              borderRadius: theme.radius.md,
              backgroundColor: theme.color.accentWash,
            }}
          >
            <Text style={[typeScale.body, { color: theme.color.accent }]}>
              Being read. A long meeting takes a minute or two — this updates on its own.
            </Text>
          </View>
        )}
        {/* Failed, or never registered. Both mean audio in storage that
            nothing is going to read, and both are answered by the same
            button — the server works out which by asking storage. The audio
            is intact either way, which is what makes offering this honest
            rather than hopeful. */}
        {(recording.status === 'failed' || recording.status === 'pending') && (
          <View
            style={{
              padding: theme.space[3],
              borderRadius: theme.radius.md,
              backgroundColor: theme.color.dangerWash,
              gap: theme.space[3],
            }}
          >
            <Text style={[typeScale.body, { color: theme.color.danger }]}>
              {recording.status === 'pending'
                ? 'This never finished being sent for reading. The audio is here.'
                : (recording.error ?? 'That recording could not be read.')}
            </Text>
            <Button
              label={retrying ? 'Trying…' : 'Try again'}
              variant="ghost"
              disabled={retrying}
              onPress={() => {
                setRetrying(true);
                void flow.retry(recording.id).then((ok) => {
                  setRetrying(false);
                  if (ok) onReload();
                });
              }}
            />
          </View>
        )}

        {/* Language, and reading it aloud. Above the written half because it
            changes everything below it. */}
        {recording.status === 'ready' && recording.summary ? (
          <View style={{ gap: theme.space[2] }}>
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: theme.space[2] }}>
              {LANGUAGES.map((option) => {
                const selected = shown === option.code;
                return (
                  <Pressable
                    key={option.code}
                    onPress={() => void chooseLanguage(option.code)}
                    disabled={translating}
                    accessibilityRole="button"
                    accessibilityState={{ selected, disabled: translating }}
                    style={{
                      borderWidth: 1,
                      borderColor: selected ? theme.color.accent : theme.color.rule,
                      backgroundColor: selected ? theme.color.accentWash : 'transparent',
                      borderRadius: 999,
                      paddingVertical: theme.space[1],
                      paddingHorizontal: theme.space[3],
                      opacity: translating ? 0.5 : 1,
                    }}
                  >
                    <Text
                      style={[
                        typeScale.caption,
                        { color: selected ? theme.color.accent : theme.color.inkSoft },
                      ]}
                    >
                      {option.label}
                    </Text>
                  </Pressable>
                );
              })}
              <Button
                label={speaking ? 'Stop' : 'Read aloud'}
                variant="ghost"
                disabled={translating || !hasVoice}
                onPress={speak}
              />
            </View>
            {translating ? (
              <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>Translating…</Text>
            ) : !hasVoice ? (
              // Said, rather than left as a dead button somebody keeps pressing.
              <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
                No {LANGUAGES.find((l) => l.code === shown)?.label} voice on this phone.
              </Text>
            ) : null}
          </View>
        ) : null}

        {reading.summary ? (
          <Section title="Summary">
            <Text style={[typeScale.body, { color: theme.color.inkMid }]}>
              {reading.summary}
            </Text>
          </Section>
        ) : null}

        {reading.key_points.length ? (
          <Section title="Important points">
            {reading.key_points.map((point, index) => (
              <Text key={index} style={[typeScale.body, { color: theme.color.inkMid }]}>
                • {point}
              </Text>
            ))}
          </Section>
        ) : null}

        {reading.action_items.length ? (
          <Section title="Action items">
            {reading.action_items.map((item, index) => (
              <View
                key={index}
                style={{
                  padding: theme.space[3],
                  borderRadius: theme.radius.md,
                  borderWidth: 1,
                  borderColor: theme.color.rule,
                  gap: 2,
                }}
              >
                <Text style={[typeScale.body, { color: theme.color.ink }]}>{item.what}</Text>
                {/* Said rather than guessed. A name or date nobody
                    mentioned is worse than an honest blank. */}
                <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
                  {[
                    /* Through the map, so an item the extraction could only
                       attribute to "Speaker 2" reads as a person once
                       somebody has said who that was. The words are not
                       edited — what is replaced is a label that means
                       nothing to a reader. */
                    item.who ? speakerName(item.who, speakers) : 'Nobody named',
                    item.due ?? 'No deadline said',
                  ].join(' · ')}
                </Text>
              </View>
            ))}
          </Section>
        ) : null}

        {/* The titles follow the chip too. They come from the obligation
            rows rather than from the summary, so nothing in the reading
            covered them: an English reading showed "Being tracked: ఒక థమ్స్
            అప్ తీసుకోరావాలి", which was the one line on the screen somebody
            reading in English could not read. */}
        <TrackedRoster recordingId={recording.id} titles={reading.tasks} epoch={rosterEpoch} />

        {/* Who was speaking.

            Listed from the spoken segments rather than the translated ones:
            a translation keeps the original labels, and the voices in a
            recording do not change with the language it is read in.

            Above the transcript because it is what makes the transcript
            readable — `Speaker 2` is a placeholder, and one tap turns the
            whole page into names. */}
        {voiceLabels.length ? (
          <Section title="Who was speaking">
            <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
              Tok-Tok can hear that the voices are different. Say who they are and the tasks go
              to the right people.
            </Text>
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: theme.space[2] }}>
              {voiceLabels.map((label) => {
                const voice = speakers[label];
                const named = Boolean(voice?.name || voice?.user_id);
                return (
                  <Pressable
                    key={label}
                    accessibilityRole="button"
                    accessibilityLabel={
                      named ? `${label} is ${speakerName(label, speakers)}` : `Say who ${label} is`
                    }
                    onPress={() => setNaming(label)}
                    disabled={savingVoice}
                    hitSlop={6}
                    style={{
                      minHeight: 44,
                      justifyContent: 'center',
                      paddingHorizontal: theme.space[4],
                      borderRadius: theme.radius.full,
                      borderWidth: 1,
                      borderColor: named ? theme.color.accent : theme.color.rule,
                      backgroundColor: named ? theme.color.accentWash : theme.color.surface,
                      opacity: savingVoice ? 0.6 : 1,
                    }}
                  >
                    <Text style={[typeScale.caption, { color: theme.color.inkSoft, fontSize: 10 }]}>
                      {label}
                    </Text>
                    <Text style={[typeScale.body, { color: theme.color.ink }]}>
                      {voice?.is_me
                        ? /* Named "Me" rather than by their own name: this is
                             the answer that decides whether a task is theirs,
                             and it should read as that answer. */
                          'Me'
                        : named
                          ? speakerName(label, speakers)
                          : 'Tap to say who'}
                    </Text>
                  </Pressable>
                );
              })}
            </View>
            {voiceNote ? (
              <Text style={[typeScale.caption, { color: theme.color.accent }]}>{voiceNote}</Text>
            ) : null}
            {flow.error ? (
              <Text style={[typeScale.caption, { color: theme.color.danger }]}>{flow.error}</Text>
            ) : null}
          </Section>
        ) : null}

        {segments.length ? (
          <Section title="Transcript">
            {/* The words as they were spoken, one tap away — offered only
                when what is on screen is a translation of them. */}
            {transcriptIsTranslated && (
              <Pressable onPress={() => setSpokenTranscript((value) => !value)} hitSlop={8}>
                <Text style={[typeScale.caption, { color: theme.color.accent }]}>
                  {spokenTranscript
                    ? `Show in ${languageLabel(shown)}`
                    : /* Named, not just "original". Somebody looking at an
                         English rendering of a Telugu conversation wants to
                         know that the other version is the Telugu, rather
                         than guessing what "original" means here. */
                      `Show what was said in ${languageLabel(original)}`}
                </Text>
              </Pressable>
            )}
            {segments.map((segment, index) => (
              <View key={index} style={{ gap: 2 }}>
                {(segment.speaker || segment.start) && (
                  <Text
                    style={[
                      typeScale.caption,
                      { color: theme.color.inkSoft, fontSize: 10, fontWeight: '600' },
                    ]}
                  >
                    {[segment.start, speakerName(segment.speaker, speakers)]
                      .filter(Boolean)
                      .join('  ')}
                  </Text>
                )}
                <Text style={[typeScale.body, { color: theme.color.inkMid }]}>{segment.text}</Text>
              </View>
            ))}
          </Section>
        ) : null}

        {/* Read it again, for a recording that came back wrong rather than
            failed.
      
            The transcript is an unrepeatable artefact of one model call, and
            that call can be poor in ways nothing downstream can repair: the
            romanised Telugu that started this was a transcription the
            instructions no longer permit, sitting in a row that was
            otherwise perfectly `ready`. Re-reading is the only way to get a
            better one, and the audio is still in storage.
      
            It also clears the cached translations, which belong to the
            transcript being replaced — see `retry` on the server. */}
        <Button
          label={retrying ? 'Reading again…' : 'Read it again'}
          variant="ghost"
          disabled={retrying}
          onPress={() => {
            setRetrying(true);
            void flow.retry(recording.id).then((ok) => {
              setRetrying(false);
              if (ok) onReload();
            });
          }}
        />

        <Button
          label="Delete recording"
          variant="danger"
          onPress={() => {
            void flow.remove(recording.id);
            onBack();
          }}
        />
      </ScrollView>

      {naming ? (
        <SpeakerSheet
          label={naming}
          current={speakers[naming]}
          busy={savingVoice}
          onChoose={(choice) => void nameVoice(naming, choice)}
          onClose={() => setNaming(null)}
        />
      ) : null}
    </Screen>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  const theme = useTheme();
  return (
    <View style={{ gap: theme.space[2] }}>
      <Text style={[typeScale.label, { color: theme.color.ink }]}>{title}</Text>
      {children}
    </View>
  );
}

/**
 * The obligations this meeting produced, if any.
 *
 * Shown only for accounts on the obligation rollout, and only when the
 * reading produced some — a heading over an empty list would suggest the
 * extraction failed, when most meetings commit nobody to anything.
 */
function TrackedRoster({
  recordingId,
  titles,
  epoch = 0,
}: {
  recordingId: string;
  /** Translated task text by obligation id, for whichever chip is selected. */
  titles: Record<string, string>;
  /**
   * Bumped by the parent to force a re-read.
   *
   * These rows can change without the recording id changing — naming the
   * voices re-decides who each task belongs to — and this list is the only
   * place on the screen that shows the result.
   */
  epoch?: number;
}) {
  const enabled = useObligationsUi();
  const [items, setItems] = useState<ObligationDetail[]>([]);

  useEffect(() => {
    if (!enabled) return;
    let alive = true;
    void (async () => {
      try {
        const result = await api.GET('/v1/recordings/{recording_id}/obligations', {
          params: { path: { recording_id: recordingId } },
        });
        if (alive) setItems(result.data?.obligations ?? []);
      } catch {
        // Silent: the summary above is the point of this screen, and a
        // roster that could not load must not make the rest look broken.
      }
    })();
    return () => {
      alive = false;
    };
  }, [enabled, recordingId, epoch]);

  if (!enabled) return null;
  // Keyed by id rather than by position: this list and the action items are
  // two different lists, and a task can be dismissed or deleted between the
  // two being read — a positional map would then put one task's words under
  // another's.
  const shown = items.map((item) =>
    titles[item.id] ? { ...item, task: titles[item.id] as string } : item,
  );
  return <Roster items={shown} />;
}
