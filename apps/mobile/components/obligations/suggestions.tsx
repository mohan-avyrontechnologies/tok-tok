/**
 * The tasks Tok-Tok heard, waiting on a decision.
 *
 * A section above the four views rather than a fifth tab. Four fit across a
 * phone without scrolling, which is most of the point of there being four
 * rather than seven — and a fifth would spend that on a view which is empty
 * for most people most of the time.
 *
 * The section suits these rows better anyway. They are the only ones on the
 * screen *blocked on the reader*: until each is confirmed or dismissed it
 * does nothing at all. They arrive in bursts, after a recording. And they go
 * away once decided, which is the opposite of a tab — a tab that is usually
 * empty hides them, while a section that appears only when there is something
 * to decide cannot be missed.
 *
 * ## Both buttons, every time
 *
 * Confirm and Dismiss sit side by side with equal weight, and neither is a
 * swipe. The agent is wrong sometimes and the cost of its two mistakes is not
 * symmetric: a wrongly confirmed task nags somebody about nothing, and a
 * wrongly dismissed one loses something they agreed to do. A swipe makes the
 * second of those a thing you can do with your thumb while scrolling, so
 * there is no swipe here.
 *
 * Dismiss is also not styled as destructive. It is not deleting work — it is
 * telling the agent it misheard, which is ordinary and will happen often.
 *
 * ## Why the importance is editable here and nowhere else
 *
 * `medical` is reminded every five minutes and overrides the person's quiet
 * hours. The extraction prompt is told what that costs, which helps and does
 * not settle it — a model reading "don't forget, it's important" as medical
 * produces a three in the morning alarm about a slide deck.
 *
 * This card is the last cheap place to catch that. The badge shows what the
 * agent decided, tapping it opens the three choices with their actual
 * consequences written out, and the choice travels in the same request as the
 * confirmation. A wrong label fixed here costs one tap; found at 3 a.m. it
 * costs the feature.
 */
import { useState } from 'react';
import { Pressable, Text, View } from 'react-native';

import { SUGGESTED } from '@/lib/obligation-views';
import type { ObligationFlow, ViewItem } from '@/lib/obligations';
import {
  IMPORTANCE_EFFECTS,
  IMPORTANCE_LABELS,
  IMPORTANCES,
  importanceOf,
  type Importance,
} from '@/lib/task-importance';
import { useTheme, type as typeScale } from '@/lib/theme';

export function Suggestions({ flow }: { flow: ObligationFlow }) {
  const theme = useTheme();
  const items = flow.views.suggested ?? [];

  // Nothing to decide, nothing on screen. No empty state, because an empty
  // state here would be a permanent explanation of a feature most people are
  // not using at this moment.
  if (items.length === 0) return null;

  return (
    <View style={{ gap: theme.space[2] }}>
      <Text style={[typeScale.label, { color: theme.color.inkMid }]}>
        {SUGGESTED.heading(items.length)}
      </Text>
      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>{SUGGESTED.explain}</Text>

      {items.map((item) => (
        <SuggestionRow key={item.id} item={item} flow={flow} />
      ))}
    </View>
  );
}

function SuggestionRow({ item, flow }: { item: ViewItem; flow: ObligationFlow }) {
  const theme = useTheme();
  // What will be sent, starting from what the agent decided. Local to the
  // row, because changing it is part of confirming rather than a separate
  // edit: nothing is written until Confirm is pressed.
  const [importance, setImportance] = useState<Importance>(() => importanceOf(item.importance));
  const [picking, setPicking] = useState(false);

  return (
    <View
      style={{
        backgroundColor: theme.color.accentWash,
        borderRadius: theme.radius.md,
        padding: theme.space[4],
        gap: theme.space[3],
      }}
    >
      <Text style={[typeScale.body, { color: theme.color.ink }]}>{item.title}</Text>

      {/* The context, as one line of plain text. Chips were the obvious
          alternative and are worse here: three of them on a narrow screen
          wrap into a second row and start to look like controls, and none of
          this is tappable. */}
      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>{contextOf(item)}</Text>

      {/* What it will do if confirmed, and the way to change it. Collapsed to
          one badge by default: three segmented buttons on every row would
          make a list of four suggestions look like a settings screen. */}
      {picking ? (
        <View style={{ gap: theme.space[2] }}>
          <View style={{ flexDirection: 'row', gap: theme.space[2] }}>
            {IMPORTANCES.map((option) => (
              <Pressable
                key={option}
                onPress={() => {
                  setImportance(option);
                  setPicking(false);
                }}
                accessibilityRole="radio"
                accessibilityState={{ selected: option === importance }}
                accessibilityLabel={`${IMPORTANCE_LABELS[option]}. ${IMPORTANCE_EFFECTS[option]}`}
                style={{
                  flex: 1,
                  minHeight: 44,
                  alignItems: 'center',
                  justifyContent: 'center',
                  borderRadius: theme.radius.sm,
                  borderWidth: 1.5,
                  borderColor: option === importance ? theme.color.accent : theme.color.rule,
                  backgroundColor:
                    option === importance ? theme.color.surface : 'transparent',
                }}
              >
                <Text
                  style={[
                    typeScale.caption,
                    {
                      color: option === importance ? theme.color.accent : theme.color.inkMid,
                      fontWeight: option === importance ? '600' : '400',
                    },
                  ]}
                >
                  {IMPORTANCE_LABELS[option]}
                </Text>
              </Pressable>
            ))}
          </View>
          {/* The consequence of whatever is selected, spelled out. This is the
              sentence the whole picker exists for. */}
          <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
            {IMPORTANCE_EFFECTS[importance]}
          </Text>
        </View>
      ) : (
        <Pressable
          onPress={() => setPicking(true)}
          accessibilityRole="button"
          accessibilityLabel={`Importance: ${IMPORTANCE_LABELS[importance]}. ${IMPORTANCE_EFFECTS[importance]} Tap to change.`}
          hitSlop={6}
          style={{ alignSelf: 'flex-start' }}
        >
          <View
            style={{
              flexDirection: 'row',
              alignItems: 'center',
              gap: theme.space[2],
              paddingVertical: theme.space[1],
              paddingHorizontal: theme.space[3],
              borderRadius: theme.radius.sm,
              borderWidth: 1,
              borderColor: theme.color.rule,
              backgroundColor: theme.color.surface,
            }}
          >
            <Text style={[typeScale.caption, { color: theme.color.ink, fontWeight: '600' }]}>
              {IMPORTANCE_LABELS[importance]}
            </Text>
            <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>Change</Text>
          </View>
        </Pressable>
      )}

      <View style={{ flexDirection: 'row', gap: theme.space[2] }}>
        <Choice
          label="Confirm"
          tone="accent"
          // The chosen importance travels with the confirmation rather than
          // as a separate edit, so there is no instant in which a confirmed
          // task carries a label the person has just rejected.
          onPress={() => void flow.confirmTask(item, { importance })}
        />
        <Choice
          label="Not a task"
          tone="quiet"
          onPress={() => void flow.act(item, 'dismiss')}
        />
      </View>
    </View>
  );
}

/**
 * Who asked, where it applies, when it is due, and whether it insists.
 *
 * Assembled from whatever is actually known rather than printed with gaps.
 * Most of these are null most of the time — a tiffin mentioned at home has a
 * place and no deadline; a deck agreed in a meeting has a deadline and no
 * place — and a row reading "Asked by — · — · normal" is worse than a short
 * one.
 */
function contextOf(item: ViewItem): string {
  const parts: string[] = [];

  const who = item.other_party_name ?? item.asked_by_text;
  if (who) parts.push(`Asked by ${who}`);

  if (item.place_text) parts.push(item.place_text);

  if (item.deadline_at) {
    try {
      parts.push(
        new Date(item.deadline_at).toLocaleString(undefined, {
          weekday: 'short',
          hour: 'numeric',
          minute: '2-digit',
        }),
      );
    } catch {
      // A locale the engine does not have. The task and the rest of the line
      // are still worth showing.
    }
  }

  // No importance here. It used to be printed in this line, and now has its
  // own badge directly below — saying it twice would make the badge look like
  // a repeat rather than a control.
  if (item.source_kind === 'recording') parts.push('Heard in a recording');
  else if (item.source_kind === 'message') parts.push('Read in a chat');

  return parts.join(' · ');
}

function Choice({
  label,
  tone,
  onPress,
}: {
  label: string;
  tone: 'accent' | 'quiet';
  onPress: () => void;
}) {
  const theme = useTheme();
  const accent = tone === 'accent';

  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={label}
      style={{
        flex: 1,
        minHeight: 44,
        alignItems: 'center',
        justifyContent: 'center',
        borderRadius: theme.radius.sm,
        borderWidth: 1.5,
        borderColor: accent ? theme.color.accent : theme.color.rule,
        backgroundColor: accent ? theme.color.accent : 'transparent',
      }}
    >
      <Text
        style={[
          typeScale.body,
          {
            color: accent ? theme.color.surface : theme.color.inkMid,
            fontWeight: accent ? '600' : '400',
          },
        ]}
      >
        {label}
      </Text>
    </Pressable>
  );
}
