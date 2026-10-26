/**
 * Personal Notes, on a phone.
 *
 * A tab rather than a sheet, because the things you have agreed to are
 * somewhere you go to look as often as somewhere you go to add — unlike
 * voice routing, which is always a single errand and belongs in a dialog.
 *
 * Called Notes rather than Reminders because a reminder is only one of the
 * things that lands here. A promise somebody made, a reply you owe, a
 * follow-up due on Friday — all of them are commitments this section keeps
 * track of, and only some of them ring.
 *
 * English only on screen, deliberately and regardless of the app's language.
 * A person may speak Telugu, Hindi or English; what they see here is the
 * English reminder that will actually be saved, because the confirmation card
 * has to show the thing itself rather than a localised description of it.
 *
 * Nothing here decides anything. Recording, two API calls, then the answers
 * rendered — the same backend the web app uses, through the same generated
 * client.
 */
import { useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  RefreshControl,
  ScrollView,
  Text,
  TextInput,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { bottomInset, useKeyboardHeight } from '@/lib/keyboard';
import Animated, { FadeIn } from 'react-native-reanimated';

import { ObligationList } from '@/components/obligations/obligation-list';
import { Suggestions } from '@/components/obligations/suggestions';
import { Button } from '@/components/ui';
import { CATEGORIES, select, type Category } from '@/lib/note-categories';
import { useObligations, useObligationsUi } from '@/lib/obligations';
import { useSocketEvent } from '@/lib/socket';
import { NameThePlace } from '@/components/obligations/name-the-place';
import { useTheme, type as typeScale } from '@/lib/theme';
import { useReminders, type Reminder, type ReminderPreview } from '@/lib/reminders';
import { useAppForeground } from '@/lib/foreground';

function formatDuration(ms: number): string {
  const total = Math.floor(ms / 1000);
  return `${Math.floor(total / 60)}:${(total % 60).toString().padStart(2, '0')}`;
}

export default function RemindersScreen() {
  const theme = useTheme();
  const insets = useSafeAreaInsets();
  const keyboard = useKeyboardHeight();
  const flow = useReminders();
  const [category, setCategory] = useState<Category>('today');

  // Which list this account gets. Null until the answer arrives, so the
  // seven chips are not drawn for a frame and then replaced.
  const fourViews = useObligationsUi();

  const obligations = useObligations();

  const buckets = {
    today: flow.today,
    overdue: flow.overdue,
    upcoming: flow.upcoming,
    all: flow.all,
  };
  const current = CATEGORIES.find((option) => option.key === category) ?? CATEGORIES[0];

  // Another device changed something, or the worker just fired one. Either
  // way the list on this screen is stale.
  //
  // Both lists, because the composer still writes reminders and one of the
  // four views shows them — so a reminder created on another device has to
  // reach whichever list is on screen.
  useSocketEvent('reminder:changed', () => {
    void flow.refresh();
    void obligations.refresh();
  });
  useSocketEvent('reminder:due', () => {
    void flow.refresh();
    void obligations.refresh();
  });
  /**
   * And the obligation events, which this screen was not listening for.
   *
   * It refreshed obligations only as a side effect of a *reminder* event,
   * which worked by accident for anything the chat path found: the old
   * assist engine creates a reminder from the same message, so a
   * `reminder:changed` arrived and swept the obligations up with it.
   *
   * A recording has no such side effect. So a task found in a recording did
   * not appear until somebody pulled to refresh — the event was there to be
   * heard and nothing on this screen was listening. The two tabs that show
   * the same rows must subscribe to the same things.
   */
  useSocketEvent('obligation:changed', () => {
    void obligations.refresh();
  });
  useSocketEvent('obligation:due', () => {
    void obligations.refresh();
  });

  const busy =
    flow.stage === 'transcribing' || flow.stage === 'parsing' || flow.stage === 'saving';

  return (
    <View style={{ flex: 1, backgroundColor: theme.color.ground }}>
      <View
        style={{
          paddingTop: insets.top + theme.space[3],
          paddingHorizontal: theme.space[5],
          paddingBottom: theme.space[3],
          backgroundColor: theme.color.surface,
          borderBottomWidth: 1,
          borderBottomColor: theme.color.ruleSoft,
        }}
      >
        <Text style={[typeScale.title, { color: theme.color.ink }]}>Reminders</Text>
      </View>

      <ScrollView
        contentContainerStyle={{
          padding: theme.space[5],
          // Room for the keyboard when it is up, so a focused input near the
          // bottom can be scrolled above it. Edge-to-edge means the window is
          // no longer resized for us; see `lib/keyboard.ts`.
          paddingBottom: bottomInset({ keyboard, safeArea: insets.bottom }) + theme.space[8],
          gap: theme.space[5],
        }}
        keyboardShouldPersistTaps="handled"
        refreshControl={
          <RefreshControl
            refreshing={false}
            onRefresh={() => {
              void flow.refresh();
              void obligations.refresh();
            }}
          />
        }
      >
        {flow.stage === 'recording' ? (
          <Recording
            level={flow.level}
            elapsedMs={flow.elapsedMs}
            onCancel={flow.cancelRecording}
            onFinish={() => void flow.finishRecording()}
          />
        ) : busy ? (
          <Working
            label={
              flow.stage === 'transcribing'
                ? 'Making out the words'
                : flow.stage === 'saving'
                  ? 'Setting…'
                  : 'Working out when'
            }
          />
        ) : flow.stage === 'confirming' && flow.preview ? (
          <ConfirmCard
            preview={flow.preview}
            title={flow.title}
            onTitle={flow.setTitle}
            onCancel={flow.dismissPreview}
            onConfirm={(placeId) => void flow.confirm(placeId)}
          />
        ) : flow.stage === 'choosing' && flow.preview ? (
          <ChooseOne
            preview={flow.preview}
            onPick={(id) => void flow.pick(id)}
            onCancel={flow.dismissPreview}
          />
        ) : (
          <Composer
            text={flow.text}
            onText={flow.setText}
            onSubmit={() => void flow.understand()}
            onSpeak={() => void flow.startRecording()}
          />
        )}

        {flow.question && (
          <Animated.View
            entering={FadeIn.duration(160)}
            style={{
              borderWidth: 1,
              borderColor: theme.color.accent,
              backgroundColor: theme.color.accentWash,
              borderRadius: theme.radius.lg,
              padding: theme.space[3],
            }}
          >
            <Text style={[typeScale.body, { color: theme.color.ink }]}>{flow.question}</Text>
          </Animated.View>
        )}

        {flow.error && (
          <Text style={[typeScale.label, { color: theme.color.danger }]}>{flow.error}</Text>
        )}

        {/* Above the views, and only when there is something to decide.
            Gated on the same flag as the list below it: the two are one
            screen, and a suggestions section floating over the old
            seven-category list would be the new feature half-landed. */}
        {flow.stage !== 'confirming' && flow.stage !== 'choosing' && fourViews === true && (
          <Suggestions flow={obligations} />
        )}

        {flow.stage !== 'confirming' &&
          flow.stage !== 'choosing' &&
          fourViews === true && <ObligationList flow={obligations} />}

        {flow.stage !== 'confirming' &&
          flow.stage !== 'choosing' &&
          obligations.error &&
          fourViews === true && (
            <Text style={[typeScale.label, { color: theme.color.danger }]}>
              {obligations.error}
            </Text>
          )}

        {flow.stage !== 'confirming' && flow.stage !== 'choosing' && fourViews === false && (
          <>
            {/* Horizontally scrolling because seven will not fit, and
                wrapping them onto two rows would push the list below the
                fold on a small phone. The selected one is the heading. */}
            <ScrollView
              horizontal
              showsHorizontalScrollIndicator={false}
              contentContainerStyle={{ gap: theme.space[2], paddingRight: theme.space[4] }}
            >
              {CATEGORIES.map((option) => {
                const selected = option.key === category;
                const count = select(option.key, buckets).length;
                return (
                  <Pressable
                    key={option.key}
                    onPress={() => setCategory(option.key)}
                    accessibilityRole="button"
                    accessibilityState={{ selected }}
                    style={{
                      flexDirection: 'row',
                      alignItems: 'center',
                      gap: theme.space[2],
                      borderWidth: 1,
                      borderColor: selected ? theme.color.accent : theme.color.rule,
                      backgroundColor: selected ? theme.color.accentWash : 'transparent',
                      borderRadius: 999,
                      paddingVertical: theme.space[2],
                      paddingHorizontal: theme.space[3],
                    }}
                  >
                    <Text
                      style={[
                        typeScale.label,
                        { color: selected ? theme.color.accent : theme.color.inkSoft },
                      ]}
                    >
                      {option.label}
                    </Text>
                    {/* Only when there is something to count. A row of
                        zeroes is noise, and the one number that matters —
                        three things overdue — is lost in it. */}
                    {count > 0 && (
                      <Text
                        style={[
                          typeScale.caption,
                          {
                            color: selected ? theme.color.accent : theme.color.inkSoft,
                            fontWeight: '600',
                          },
                        ]}
                      >
                        {count}
                      </Text>
                    )}
                  </Pressable>
                );
              })}
            </ScrollView>

            <Section
              heading={current.label}
              empty={current.empty}
              reminders={select(category, buckets)}
              loading={flow.loading}
              onAct={flow.act}
            />
          </>
        )}
      </ScrollView>
    </View>
  );
}

function Composer({
  text,
  onText,
  onSubmit,
  onSpeak,
}: {
  text: string;
  onText: (value: string) => void;
  onSubmit: () => void;
  onSpeak: () => void;
}) {
  const theme = useTheme();
  return (
    <View style={{ gap: theme.space[3] }}>
      <TextInput
        value={text}
        onChangeText={onText}
        placeholder="Remind me tomorrow at 10 AM to call Abhilash"
        placeholderTextColor={theme.color.inkSoft}
        multiline
        accessibilityLabel="What should I remind you about?"
        style={[
          typeScale.body,
          {
            minHeight: 72,
            color: theme.color.ink,
            backgroundColor: theme.color.surface,
            borderWidth: 1,
            borderColor: theme.color.rule,
            borderRadius: theme.radius.lg,
            paddingHorizontal: theme.space[4],
            paddingVertical: theme.space[3],
            textAlignVertical: 'top',
          },
        ]}
      />
      <View style={{ flexDirection: 'row', gap: theme.space[3], alignItems: 'center' }}>
        <Button label="Continue" onPress={onSubmit} disabled={!text.trim()} />
        <Pressable
          onPress={onSpeak}
          accessibilityRole="button"
          accessibilityLabel="Say it instead"
          style={{
            minHeight: 48,
            justifyContent: 'center',
            paddingHorizontal: theme.space[4],
            borderRadius: 999,
            borderWidth: 1,
            borderColor: theme.color.rule,
          }}
        >
          <Text style={[typeScale.label, { color: theme.color.inkMid }]}>Say it instead</Text>
        </Pressable>
      </View>
    </View>
  );
}

/**
 * The confirmation card — the screen the whole feature rests on.
 *
 * What it says is exactly what gets saved, which is why the title is an
 * input and not a label: a misheard word should be fixable before it becomes
 * a reminder rather than after.
 */
function ConfirmCard({
  preview,
  title,
  onTitle,
  onCancel,
  onConfirm,
}: {
  preview: ReminderPreview;
  title: string;
  onTitle: (value: string) => void;
  onCancel: () => void;
  onConfirm: (placeId?: string) => void;
}) {
  const theme = useTheme();
  return (
    <Animated.View
      entering={FadeIn.duration(160)}
      style={{
        gap: theme.space[3],
        backgroundColor: theme.color.surface,
        borderWidth: 1,
        borderColor: theme.color.rule,
        borderRadius: theme.radius.xl,
        padding: theme.space[4],
      }}
    >
      <Text
        style={[
          typeScale.caption,
          { color: theme.color.inkSoft, letterSpacing: 1.2, textTransform: 'uppercase' },
        ]}
      >
        Reminder
      </Text>

      <TextInput
        value={title}
        onChangeText={onTitle}
        accessibilityLabel="Reminder title"
        style={[typeScale.heading, { color: theme.color.ink, padding: 0 }]}
      />

      {preview.due_label ? (
        <Text style={[typeScale.body, { color: theme.color.inkMid }]}>{preview.due_label}</Text>
      ) : null}
      {preview.recurrence && (
        <Text style={[typeScale.label, { color: theme.color.inkSoft }]}>
          Repeats · {preview.recurrence.label}
        </Text>
      )}

      {/* A reminder that named a place rather than a time.
          
          The place has to be resolved before this can be saved: the words
          are not a coordinate and a fence needs one. `NameThePlace` asks
          once — biased by where this phone is, which is how "Aminpur" comes
          back as the Aminpur near Hyderabad — and remembers the answer for
          ever, so the next task naming it never asks again. */}
      {preview.place_text ? (
        <View style={{ gap: theme.space[2] }}>
          <NameThePlace
            said={preview.place_text}
            onChosen={(place) => onConfirm(place.id)}
            onGiveUp={onCancel}
          />
          {/* What was understood about the journey, and what will actually
              happen about it — which is nothing, because no trigger can
              express "while heading somewhere". Said rather than quietly
              dropped: narrowing somebody's request is their business to
              know about. */}
          {preview.heading_to ? (
            <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
              You said on the way to {preview.heading_to}. Tok-Tok will remind you near{' '}
              {preview.place_text} whenever you are there — it cannot tell which way you are
              heading.
            </Text>
          ) : null}
          {preview.heading_to && !preview.destination_known ? (
            <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
              Save {preview.heading_to} in Places and Tok-Tok can use it next time.
            </Text>
          ) : null}
        </View>
      ) : null}

      <View style={{ flexDirection: 'row', gap: theme.space[3], marginTop: theme.space[2] }}>
        <Pressable
          onPress={onCancel}
          accessibilityRole="button"
          style={{
            minHeight: 48,
            justifyContent: 'center',
            paddingHorizontal: theme.space[4],
            borderRadius: 999,
            borderWidth: 1,
            borderColor: theme.color.rule,
          }}
        >
          <Text style={[typeScale.label, { color: theme.color.inkMid }]}>Cancel</Text>
        </Pressable>
        {/* Hidden for a place reminder: choosing the place *is* the
            confirmation there, and a button beside it would offer to save a
            reminder with nowhere to fire. */}
        {preview.place_text ? null : (
          <Button label="Set Reminder" onPress={() => onConfirm()} disabled={!title.trim()} />
        )}
      </View>
    </Animated.View>
  );
}

/** More than one reminder matched. The user picks; nothing was changed. */
function ChooseOne({
  preview,
  onPick,
  onCancel,
}: {
  preview: ReminderPreview;
  onPick: (id: string) => void;
  onCancel: () => void;
}) {
  const theme = useTheme();
  return (
    <View style={{ gap: theme.space[3] }}>
      <Text style={[typeScale.bodyMedium, { color: theme.color.ink }]}>
        Which one did you mean?
      </Text>
      <Text style={[typeScale.label, { color: theme.color.inkSoft }]}>
        More than one reminder matches that. Choose one.
      </Text>
      {preview.matches.map((match) => (
        <Pressable
          key={match.id}
          onPress={() => onPick(match.id)}
          accessibilityRole="button"
          style={{
            minHeight: 48,
            justifyContent: 'center',
            gap: 2,
            backgroundColor: theme.color.surface,
            borderWidth: 1,
            borderColor: theme.color.rule,
            borderRadius: theme.radius.lg,
            paddingHorizontal: theme.space[4],
            paddingVertical: theme.space[3],
          }}
        >
          <Text style={[typeScale.bodyMedium, { color: theme.color.ink }]}>{match.title}</Text>
          <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
            {match.due_label}
          </Text>
        </Pressable>
      ))}
      <Pressable onPress={onCancel} accessibilityRole="button" style={{ minHeight: 44, justifyContent: 'center' }}>
        <Text style={[typeScale.label, { color: theme.color.inkSoft }]}>Cancel</Text>
      </Pressable>
    </View>
  );
}

function Section({
  heading,
  empty,
  reminders,
  loading,
  onAct,
}: {
  heading: string;
  empty: string;
  reminders: Reminder[];
  loading: boolean;
  onAct: (
    id: string,
    action: 'complete' | 'snooze' | 'cancel' | 'pause' | 'resume',
  ) => Promise<void>;
}) {
  const theme = useTheme();
  return (
    <View style={{ gap: theme.space[3] }}>
      <Text
        style={[
          typeScale.caption,
          { color: theme.color.inkSoft, letterSpacing: 1.2, textTransform: 'uppercase' },
        ]}
      >
        {heading}
      </Text>
      {loading ? (
        <ActivityIndicator color={theme.color.accent} />
      ) : reminders.length === 0 ? (
        // A line rather than the full EmptyState: two of these stack on one
        // screen, and two centred illustrations would push the composer off
        // the top on a small phone.
        <Text style={[typeScale.body, { color: theme.color.inkSoft }]}>{empty}</Text>
      ) : (
        reminders.map((reminder) => (
          <Row key={reminder.id} reminder={reminder} onAct={onAct} />
        ))
      )}
    </View>
  );
}

function Row({
  reminder,
  onAct,
}: {
  reminder: Reminder;
  onAct: (
    id: string,
    action: 'complete' | 'snooze' | 'cancel' | 'pause' | 'resume',
  ) => Promise<void>;
}) {
  const theme = useTheme();
  const detail = [
    reminder.due_label,
    reminder.recurrence?.label,
    reminder.status === 'paused' ? 'Paused' : null,
    reminder.snoozed ? 'Snoozed' : null,
  ]
    .filter(Boolean)
    .join(' · ');

  return (
    <View
      style={{
        gap: theme.space[3],
        backgroundColor: theme.color.surface,
        borderWidth: 1,
        borderColor: theme.color.rule,
        borderRadius: theme.radius.lg,
        padding: theme.space[4],
      }}
    >
      <View style={{ gap: 2 }}>
        <Text style={[typeScale.bodyMedium, { color: theme.color.ink }]}>{reminder.title}</Text>
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>{detail}</Text>
      </View>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: theme.space[2] }}>
        <RowAction label="Done" onPress={() => void onAct(reminder.id, 'complete')} />
        <RowAction label="Snooze" onPress={() => void onAct(reminder.id, 'snooze')} />
        {reminder.recurrence && (
          <RowAction
            label={reminder.status === 'paused' ? 'Resume' : 'Pause'}
            onPress={() =>
              void onAct(reminder.id, reminder.status === 'paused' ? 'resume' : 'pause')
            }
          />
        )}
        <RowAction label="Cancel" onPress={() => void onAct(reminder.id, 'cancel')} />
      </View>
    </View>
  );
}

function RowAction({ label, onPress }: { label: string; onPress: () => void }) {
  const theme = useTheme();
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={label}
      style={{
        minHeight: 44,
        justifyContent: 'center',
        paddingHorizontal: theme.space[3],
        borderRadius: 999,
        borderWidth: 1,
        borderColor: theme.color.rule,
      }}
    >
      <Text style={[typeScale.caption, { color: theme.color.inkMid }]}>{label}</Text>
    </Pressable>
  );
}

function Recording({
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
    <View style={{ alignItems: 'center', gap: theme.space[4], paddingVertical: theme.space[4] }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', height: 48, gap: 3 }}>
        {Array.from({ length: BARS }, (_, index) => {
          const distance = Math.abs(index - BARS / 2) / (BARS / 2);
          return (
            <View
              key={index}
              style={{
                width: 3,
                borderRadius: 999,
                backgroundColor: theme.color.accent,
                height: Math.max(3, level * 42 * (1 - distance * 0.6)),
              }}
            />
          );
        })}
      </View>
      <Text style={[typeScale.label, { color: theme.color.inkMid }]}>
        Listening · {formatDuration(elapsedMs)}
      </Text>
      <View style={{ flexDirection: 'row', gap: theme.space[3] }}>
        <Pressable
          onPress={onCancel}
          accessibilityRole="button"
          style={{
            minHeight: 48,
            justifyContent: 'center',
            paddingHorizontal: theme.space[4],
            borderRadius: 999,
            borderWidth: 1,
            borderColor: theme.color.rule,
          }}
        >
          <Text style={[typeScale.label, { color: theme.color.inkMid }]}>Cancel</Text>
        </Pressable>
        <Button label="Continue" onPress={onFinish} />
      </View>
    </View>
  );
}

function Working({ label }: { label: string }) {
  const theme = useTheme();
  return (
    <View
      style={{
        flexDirection: 'row',
        alignItems: 'center',
        gap: theme.space[3],
        paddingVertical: theme.space[4],
      }}
      accessibilityRole="progressbar"
    >
      <ActivityIndicator color={theme.color.accent} />
      <Text style={[typeScale.body, { color: theme.color.inkMid }]}>{label}</Text>
    </View>
  );
}
