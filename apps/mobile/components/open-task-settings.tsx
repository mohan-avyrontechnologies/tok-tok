/**
 * When a task with no time and no place starts reminding you.
 *
 * Such a task used to say nothing, ever. The reasoning was that a task with
 * no "by when" has no moment to remind at, and inventing one would invent a
 * deadline nobody said — right about the deadline and wrong about the
 * reminder. "Call the bank" is a thing somebody asked to be reminded of, and
 * silence decided on their behalf that they did not mean it.
 *
 * ## Not local to this phone
 *
 * Unlike the alarm length and the app lock. Those are about the device in
 * your hand; this is about when the *server* decides to send anything at all,
 * so it has to live on the account — and two phones disagreeing about it
 * would mean one of them silently never rang.
 *
 * ## Why a short list and not a number of minutes
 *
 * The useful answers are four. A minutes field invites somebody to type 2,
 * get pestered every two minutes for an afternoon, and turn tasks off
 * altogether — which is the outcome this whole feature exists to avoid.
 *
 * "Only when I ask" is the old behaviour, kept deliberately. Somebody who
 * works from the list rather than from notifications should be able to say
 * so, and an assistant with no off switch is one that gets muted wholesale.
 */
import { useState } from 'react';
import { Pressable, Text, View } from 'react-native';

import { api } from '@/lib/api';
import { useTheme, type as typeScale } from '@/lib/theme';

/** The four, with what each one actually does. */
export const OPEN_TASK_CHOICES = [
  {
    value: 'immediately',
    label: 'Immediately',
    effect: 'Starts reminding as soon as the task exists.',
  },
  {
    value: 'after_1h',
    label: 'After 1 hour',
    effect: 'Quiet for an hour first, so a meeting does not arrive as four notifications.',
  },
  {
    value: 'after_4h',
    label: 'After 4 hours',
    effect: 'Quiet for half a working day.',
  },
  {
    value: 'when_i_ask',
    label: 'Only when I ask',
    effect: 'Never reminds you. The task waits in your list until you open it.',
  },
] as const;

export type OpenTaskChoice = (typeof OPEN_TASK_CHOICES)[number]['value'];

export function OpenTaskSettings({
  value,
  onChanged,
}: {
  value: string;
  onChanged: (next: OpenTaskChoice) => void;
}) {
  const theme = useTheme();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function choose(next: OpenTaskChoice) {
    if (busy || next === value) return;
    setBusy(true);
    setError(null);
    try {
      const { data, error: refused } = await api.PATCH('/v1/users/me', {
        body: { open_task_reminders: next },
      });
      if (refused || !data) {
        setError('That could not be saved.');
        return;
      }
      onChanged(next);
    } catch {
      setError('Could not reach Tok-Tok. Check your connection.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <View style={{ gap: theme.space[3] }}>
      <View style={{ gap: 2 }}>
        <Text style={[typeScale.bodyMedium, { color: theme.color.ink }]}>
          Remind me about open tasks
        </Text>
        {/* Says which tasks this is about. "Open tasks" on its own sounds
            like every task, and somebody reading it would reasonably expect
            this to change when their deadline reminders arrive. */}
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
          Tasks with no time and no place. Ones with a deadline or a place are unaffected.
        </Text>
      </View>

      {OPEN_TASK_CHOICES.map((choice) => {
        const selected = choice.value === value;
        return (
          <Pressable
            key={choice.value}
            disabled={busy}
            onPress={() => void choose(choice.value)}
            accessibilityRole="radio"
            accessibilityState={{ selected, disabled: busy }}
            style={{
              minHeight: 44,
              justifyContent: 'center',
              gap: 2,
              paddingHorizontal: theme.space[3],
              paddingVertical: theme.space[2],
              borderRadius: theme.radius.md,
              borderWidth: 1,
              borderColor: selected ? theme.color.accent : theme.color.rule,
            }}
          >
            <Text
              style={[typeScale.label, { color: selected ? theme.color.accent : theme.color.ink }]}
            >
              {choice.label}
            </Text>
            <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
              {choice.effect}
            </Text>
          </Pressable>
        );
      })}

      {/* The part that is not configurable, said once rather than repeated
          on every option. Somebody choosing a delay is deciding when the
          asking starts, not how often it repeats — and finding out about the
          repeat afterwards is how a setting feels like a trick. */}
      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
        Once it starts, it reminds you every 15 minutes — every 5 for important and medical tasks
        — until you mark it done or snooze it.
      </Text>

      {error && <Text style={[typeScale.label, { color: theme.color.danger }]}>{error}</Text>}
    </View>
  );
}
