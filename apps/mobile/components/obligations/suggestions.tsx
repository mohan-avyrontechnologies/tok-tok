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
 */
import { Pressable, Text, View } from 'react-native';

import { SUGGESTED } from '@/lib/obligation-views';
import type { ObligationFlow, ViewItem } from '@/lib/obligations';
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

      <View style={{ flexDirection: 'row', gap: theme.space[2] }}>
        <Choice
          label="Confirm"
          tone="accent"
          onPress={() => void flow.act(item, 'confirm')}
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

  // Only when it is not the default. "Normal" on every row is noise, and the
  // two that are not normal are the ones somebody should notice before
  // agreeing to be nagged every five minutes.
  if (item.importance === 'medical') parts.push('Medical — reminds you often');
  else if (item.importance === 'important') parts.push('Important — reminds you often');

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
