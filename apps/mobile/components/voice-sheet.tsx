/**
 * Send by voice, on a phone.
 *
 * English only, deliberately and regardless of the app's language. A person
 * may speak Telugu, Hindi or English; what they see here is the English
 * message that will actually be delivered, because the review screen has to
 * show the thing itself rather than a localised description of it.
 *
 * Nothing here decides anything. Recording, then two API calls, then the
 * answers rendered — the same backend the web app uses, reached through the
 * same generated client.
 */
import { useEffect } from 'react';
import { ActivityIndicator, Pressable, ScrollView, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import Animated, {
  FadeIn,
  SlideInDown,
  SlideOutDown,
  useAnimatedStyle,
  useSharedValue,
  withRepeat,
  withTiming,
  ReduceMotion,
} from 'react-native-reanimated';

import { Button } from '@/components/ui';
import { useTheme, type as typeScale } from '@/lib/theme';
import {
  formatDuration,
  useVoiceFlow,
  type KnownDestination,
  type RoutingTarget,
} from '@/lib/voice';

const TITLES: Record<string, string> = {
  idle: 'Send by voice',
  recording: 'Listening',
  transcribing: 'Making out the words',
  analysing: 'Working out who this is for',
  deciding: 'Who this goes to',
  sending: 'Sending',
  sent: 'Sent',
};

export function VoiceSheet({
  onClose,
  onDelivered,
  destination,
}: {
  onClose: () => void;
  onDelivered: () => void;
  /**
   * Where this is going, when it is not a question.
   *
   * The thread screen passes it: being inside a conversation is the answer
   * to "who is this for", and asking anyway put a card over a screen with
   * the recipient's name at the top of it. It also skips the routing model,
   * which is the slow half of the wait.
   */
  destination?: KnownDestination;
}) {
  const theme = useTheme();
  const insets = useSafeAreaInsets();
  const flow = useVoiceFlow(onDelivered, destination);

  // The window has closed and the message stands, so the sheet goes. Done in
  // an effect rather than inside the countdown: closing is a side effect, and
  // a side effect inside a state updater runs during render.
  useEffect(() => {
    if (flow.stage === 'sent' && flow.undoLeft === 0) onClose();
  }, [flow.stage, flow.undoLeft, onClose]);

  return (
    <View style={{ position: 'absolute', inset: 0, justifyContent: 'flex-end' }}>
      <Animated.View entering={FadeIn.duration(180)} style={{ position: 'absolute', inset: 0 }}>
        <Pressable
          accessibilityLabel="Dismiss"
          onPress={onClose}
          style={{ flex: 1, backgroundColor: 'rgba(13,27,30,0.5)' }}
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
            paddingHorizontal: theme.space[6],
            paddingTop: theme.space[4],
            paddingBottom: insets.bottom + theme.space[6],
            gap: theme.space[5],
            maxHeight: '86%',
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

        <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }}>
          <Text style={[typeScale.heading, { color: theme.color.ink }]}>
            {TITLES[flow.stage] ?? 'Send by voice'}
          </Text>
          <Pressable onPress={onClose} hitSlop={12}>
            <Text style={[typeScale.label, { color: theme.color.inkSoft }]}>Close</Text>
          </Pressable>
        </View>

        {flow.stage === 'idle' && <MicStage onStart={() => void flow.start()} />}

        {flow.stage === 'recording' && (
          <RecordingStage
            level={flow.level}
            elapsedMs={flow.elapsedMs}
            onCancel={flow.cancel}
            onFinish={() => void flow.finish()}
          />
        )}

        {(flow.stage === 'transcribing' || flow.stage === 'analysing') && (
          <View style={{ gap: theme.space[4] }}>
            <Working
              label={
                flow.stage === 'transcribing'
                  ? 'Making out the words…'
                  : 'Working out who this is for…'
              }
              detail={
                flow.stage === 'transcribing'
                  ? 'Your recording is being read.'
                  : 'Matching the names you said against your contacts.'
              }
            />

          </View>
        )}

        {/* The words, as soon as they exist, and then for as long as the
            sheet is open.

            It used to be inside the two working stages, which meant it
            vanished the moment anything failed — and failing is exactly when
            it is wanted. "Could not work out who that was for" with nothing
            else on screen gives somebody no way to tell a misheard name from
            a name the resolver does not know, which are different problems
            with different fixes: say it again, or add the contact.

            The two stages are sequential calls to two different models, a
            couple of seconds each, and the transcript is known at the end of
            the first one. It is the thing the speaker actually wants to
            check. */}
        {flow.transcript ? (
          <View
            style={{
              padding: theme.space[4],
              borderRadius: theme.radius.md,
              backgroundColor: theme.color.surfaceRaised,
              gap: theme.space[1],
            }}
          >
            <Text style={[typeScale.label, { color: theme.color.inkMid }]}>
              {flow.error ? 'What it heard' : 'What you said'}
            </Text>
            <Text style={[typeScale.body, { color: theme.color.ink }]}>{flow.transcript}</Text>
            {/* Per-stage timings, because "the voice pipeline is slow" is two
                different complaints — the words took a while to come back, or
                the decision about where they go did — and they have different
                fixes. Shown rather than only logged so a report can say which
                without anybody reading a logcat. */}
            {flow.timing ? (
              <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
                {`heard in ${(flow.timing.transcribeMs / 1000).toFixed(1)}s`}
                {flow.timing.routeMs === null
                  ? destination
                    ? ` · straight to ${destination.label}`
                    : ''
                  : ` · recipient in ${(flow.timing.routeMs / 1000).toFixed(1)}s`}
              </Text>
            ) : null}
          </View>
        ) : null}

        {(flow.stage === 'deciding' || flow.stage === 'sending') && flow.routing && (
          <ScrollView
            contentContainerStyle={{ gap: theme.space[4] }}
            keyboardShouldPersistTaps="handled"
          >
            {/* The message that will be delivered, exactly as it will read.
                Not the sentence that was spoken — that included the
                instruction, and the recipient is not being told who to send
                something to. */}
            {flow.routing.message_body ? (
              <View
                style={{
                  gap: theme.space[1],
                  borderRadius: theme.radius.md,
                  borderWidth: 1,
                  borderColor: theme.color.rule,
                  backgroundColor: theme.color.ground,
                  paddingHorizontal: theme.space[4],
                  paddingVertical: theme.space[3],
                }}
              >
                <Text style={[typeScale.caption, { color: theme.color.inkSoft, letterSpacing: 0.8 }]}>
                  MESSAGE
                </Text>
                <Text style={[typeScale.body, { color: theme.color.ink }]}>
                  {flow.routing.message_body}
                </Text>
              </View>
            ) : null}

            {flow.routing.targets.length === 0 ? (
              <Text style={[typeScale.label, { color: theme.color.inkSoft }]}>
                No recipient was named. Say who it is for — “send this to Abhilash” — or close
                this and type the message instead.
              </Text>
            ) : (
              <Text style={[typeScale.caption, { color: theme.color.inkSoft, letterSpacing: 0.8 }]}>
                {flow.routing.targets.length === 1 ? 'RECIPIENT' : 'RECIPIENTS'}
              </Text>
            )}

            {flow.routing.targets.map((target) => (
              <TargetRow
                key={target.spoken}
                target={target}
                chosenId={flow.chosen[target.spoken]}
                onChoose={(id) => flow.choose(target.spoken, id)}
              />
            ))}
          </ScrollView>
        )}

        {flow.stage === 'sent' && (
          <View
            style={{
              flexDirection: 'row',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: theme.space[4],
              borderRadius: theme.radius.md,
              borderWidth: 1,
              borderColor: theme.color.accent,
              backgroundColor: theme.color.accentWash,
              paddingHorizontal: theme.space[4],
              paddingVertical: theme.space[3],
            }}
          >
            <Text style={[typeScale.label, { color: theme.color.ink, flex: 1 }]}>
              Delivered to {flow.deliveredTo.join(', ')}
            </Text>
            <Pressable onPress={() => void flow.undo()} hitSlop={10}>
              <Text style={[typeScale.bodyMedium, { color: theme.color.accentInk }]}>
                Undo ({flow.undoLeft})
              </Text>
            </Pressable>
          </View>
        )}

        {flow.error ? (
          <Animated.Text
            entering={FadeIn.duration(180)}
            style={[typeScale.label, { color: theme.color.danger }]}
          >
            {flow.error}
          </Animated.Text>
        ) : null}

        {(flow.stage === 'deciding' || flow.stage === 'sending') && flow.routing?.targets.length ? (
          <View style={{ flexDirection: 'row', gap: theme.space[3] }}>
            <Button label="Cancel" variant="ghost" onPress={onClose} style={{ flex: 1 }} />
            <Button
              label="Send"
              onPress={() => void flow.confirm()}
              loading={flow.stage === 'sending'}
              style={{ flex: 1 }}
            />
          </View>
        ) : null}
      </Animated.View>
    </View>
  );
}

/** The resting state: one microphone, and nothing competing with it. */
function MicStage({ onStart }: { onStart: () => void }) {
  const theme = useTheme();
  return (
    <View style={{ alignItems: 'center', gap: theme.space[4], paddingVertical: theme.space[4] }}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Start recording"
        onPress={onStart}
        style={({ pressed }) => ({
          width: 88,
          height: 88,
          borderRadius: 44,
          alignItems: 'center',
          justifyContent: 'center',
          backgroundColor: theme.color.accent,
          transform: [{ scale: pressed ? 0.95 : 1 }],
        })}
      >
        <MicGlyph size={36} color="#FFFFFF" />
      </Pressable>

      <View style={{ alignItems: 'center', gap: theme.space[1] }}>
        <Text style={[typeScale.bodyMedium, { color: theme.color.ink }]}>
          Hold a thought and say who it is for
        </Text>
        <Text
          style={[
            typeScale.label,
            { color: theme.color.inkSoft, textAlign: 'center', maxWidth: 300 },
          ]}
        >
          Speak in English, Hindi or Telugu. The message is sent in English.
        </Text>
      </View>
    </View>
  );
}

/**
 * Listening.
 *
 * The bars follow the microphone's own level, which is how someone knows it
 * is working before they have talked into nothing for ten seconds.
 */
function RecordingStage({
  level,
  elapsedMs,
  onCancel,
  onFinish,
}: {
  level: number;
  elapsedMs: number;
  onCancel: () => void;
  onFinish: () => void;
}) {
  const theme = useTheme();
  const BARS = 28;

  return (
    <View style={{ alignItems: 'center', gap: theme.space[5], paddingVertical: theme.space[2] }}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Stop recording"
        onPress={onFinish}
        style={({ pressed }) => ({
          width: 76,
          height: 76,
          borderRadius: 38,
          alignItems: 'center',
          justifyContent: 'center',
          backgroundColor: theme.color.danger,
          transform: [{ scale: pressed ? 0.95 : 1 }],
        })}
      >
        <View style={{ width: 22, height: 22, borderRadius: 5, backgroundColor: '#FFFFFF' }} />
      </Pressable>

      <View
        style={{ flexDirection: 'row', alignItems: 'center', gap: 3, height: 44 }}
        accessible={false}
      >
        {Array.from({ length: BARS }, (_, index) => {
          // A gentle envelope so the middle of the bank reacts most, which
          // reads as a voice rather than a level meter.
          const envelope = Math.sin((index / (BARS - 1)) * Math.PI) * 0.6 + 0.4;
          const height = Math.max(6, Math.min(44, level * envelope * 70));
          return (
            <View
              key={index}
              style={{
                width: 3,
                height,
                borderRadius: 2,
                backgroundColor: theme.color.accent,
              }}
            />
          );
        })}
      </View>

      <Text
        accessibilityLiveRegion="polite"
        style={[typeScale.label, { color: theme.color.accentInk, fontVariant: ['tabular-nums'] }]}
      >
        Recording, {formatDuration(elapsedMs)}
      </Text>

      <View style={{ flexDirection: 'row', gap: theme.space[3], alignSelf: 'stretch' }}>
        <Button label="Cancel" variant="ghost" onPress={onCancel} style={{ flex: 1 }} />
        <Button label="Done" onPress={onFinish} style={{ flex: 1 }} />
      </View>
    </View>
  );
}

function Working({ label, detail }: { label: string; detail: string }) {
  const theme = useTheme();
  const pulse = useSharedValue(0.4);

  useEffect(() => {
    pulse.value = withRepeat(
      withTiming(1, { duration: 700, reduceMotion: ReduceMotion.System }),
      -1,
      true,
      undefined,
      ReduceMotion.System,
    );
  }, [pulse]);

  const animated = useAnimatedStyle(() => ({ opacity: pulse.value }));

  return (
    <View
      accessibilityRole="progressbar"
      style={{ alignItems: 'center', gap: theme.space[3], paddingVertical: theme.space[8] }}
    >
      <Animated.View style={animated}>
        <ActivityIndicator color={theme.color.accent} />
      </Animated.View>
      <Text style={[typeScale.bodyMedium, { color: theme.color.ink }]}>{label}</Text>
      <Text style={[typeScale.label, { color: theme.color.inkSoft, textAlign: 'center' }]}>
        {detail}
      </Text>
    </View>
  );
}

/**
 * One name the speaker said.
 *
 * A confident match is a settled chip. An ambiguous one is a row of choices,
 * because the honest thing to show when two people match equally well is both
 * of them — and a group is always a choice, however certain the name.
 */
function TargetRow({
  target,
  chosenId,
  onChoose,
}: {
  target: RoutingTarget;
  chosenId?: string;
  onChoose: (id: string) => void;
}) {
  const theme = useTheme();
  const settled = target.decision === 'confident';

  return (
    <View style={{ gap: theme.space[2] }}>
      <View style={{ flexDirection: 'row', alignItems: 'baseline', gap: theme.space[2] }}>
        <Text style={[typeScale.caption, { color: theme.color.inkSoft, letterSpacing: 0.8 }]}>
          HEARD
        </Text>
        <Text style={[typeScale.label, { color: theme.color.ink, fontWeight: '600' }]}>
          “{target.spoken}”
        </Text>
      </View>

      {!settled && target.reason ? (
        <Text style={[typeScale.caption, { color: theme.color.accentInk }]}>{target.reason}</Text>
      ) : null}

      {target.candidates.length === 0 ? (
        <Text style={[typeScale.label, { color: theme.color.danger }]}>
          Nobody in your contacts matches that name.
        </Text>
      ) : (
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: theme.space[2] }}>
          {target.candidates.map((candidate) => {
            const selected = candidate.target_id === chosenId;
            return (
              <Pressable
                key={candidate.target_id}
                accessibilityRole="radio"
                accessibilityState={{ selected }}
                onPress={() => onChoose(candidate.target_id)}
                hitSlop={6}
                style={{
                  minHeight: 44,
                  justifyContent: 'center',
                  flexDirection: 'row',
                  alignItems: 'center',
                  gap: theme.space[2],
                  paddingHorizontal: theme.space[4],
                  borderRadius: theme.radius.full,
                  borderWidth: 1,
                  borderColor: selected ? theme.color.accent : theme.color.rule,
                  backgroundColor: selected ? theme.color.accentWash : theme.color.surface,
                }}
              >
                <Text
                  style={[
                    typeScale.label,
                    { color: selected ? theme.color.ink : theme.color.inkMid },
                  ]}
                >
                  {/* The full name, not the display name.

                      `display_name` is the first name, so two namesakes
                      render as "Priya" and "Priya" — a question asking which
                      Priya and answering itself with neither. The full name
                      is the only thing on this chip that can settle it, and
                      settling it is what the chip is for. */}
                  {candidate.full_name || candidate.display_name}
                </Text>
                {/* The confidence is shown, not hidden. Someone deciding
                    whether to trust a suggestion deserves to know how sure it
                    actually is. */}
                <Text
                  style={[
                    typeScale.caption,
                    {
                      color: settled ? theme.color.success : theme.color.inkSoft,
                      fontVariant: ['tabular-nums'],
                    },
                  ]}
                >
                  {Math.round(candidate.confidence * 100)}%
                </Text>
              </Pressable>
            );
          })}
        </View>
      )}
    </View>
  );
}

function MicGlyph({ size, color }: { size: number; color: string }) {
  return (
    <View style={{ width: size, height: size, alignItems: 'center', justifyContent: 'center' }}>
      <View
        style={{
          width: size * 0.34,
          height: size * 0.52,
          borderRadius: size * 0.17,
          backgroundColor: color,
        }}
      />
      <View
        style={{
          width: size * 0.56,
          height: size * 0.28,
          borderBottomLeftRadius: size * 0.28,
          borderBottomRightRadius: size * 0.28,
          borderWidth: 2.5,
          borderTopWidth: 0,
          borderColor: color,
          marginTop: -size * 0.06,
        }}
      />
      <View style={{ width: 2.5, height: size * 0.12, backgroundColor: color }} />
    </View>
  );
}
