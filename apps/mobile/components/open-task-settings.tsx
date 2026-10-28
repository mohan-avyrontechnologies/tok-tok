/**
 * The two "how long before you say anything" settings.
 *
 * Both are one list of four delays, and they are deliberately the same four:
 * immediately, an hour, four hours, or never unless asked. What differs is
 * who is being chased, and that is the whole reason there are two.
 *
 * ## Open tasks — a note to yourself
 *
 * A task with no time and no place used to say nothing, ever. The reasoning
 * was that a task with no "by when" has no moment to remind at, and inventing
 * one would invent a deadline nobody said — right about the deadline and
 * wrong about the reminder. "Call the bank" is a thing somebody asked to be
 * reminded of, and silence decided on their behalf that they did not mean it.
 *
 * ## A reply you are waiting for — somebody else being chased
 *
 * Four hours by default rather than one, because the person on the other end
 * of this is not you. An hour of quiet on your own task is politeness; an
 * hour before a friend is nudged about a message they may not have finished
 * reading is a product that makes you look impatient.
 *
 * It is the *asker's* setting, which is the non-obvious half. Read off the
 * person being chased it would be the opposite of a setting: they could turn
 * their own chasing off, and you would never learn that your question had
 * gone nowhere.
 *
 * ## Not local to this phone
 *
 * Unlike the alarm length and the app lock. Those are about the device in
 * your hand; these are about when the *server* decides to send anything at
 * all, so they live on the account — and two phones disagreeing about it
 * would mean one of them silently never rang.
 *
 * ## Why a short list and not a number of minutes
 *
 * The useful answers are four. A minutes field invites somebody to type 2,
 * get pestered every two minutes for an afternoon, and turn tasks off
 * altogether — which is the outcome this whole feature exists to avoid.
 *
 * "Only when I ask" is the old behaviour, kept deliberately in both. Somebody
 * who works from the list rather than from notifications should be able to
 * say so, and an assistant with no off switch is one that gets muted
 * wholesale.
 */
import { useState } from 'react';
import { Pressable, Text, View } from 'react-native';

import { api } from '@/lib/api';
import { useTheme, type as typeScale } from '@/lib/theme';

/** The four values both settings take. The server validates the same list. */
export type DelayChoice = 'immediately' | 'after_1h' | 'after_4h' | 'when_i_ask';

type Choice = { value: DelayChoice; label: string; effect: string };

/** The four, with what each one actually does to your own tasks. */
export const OPEN_TASK_CHOICES: readonly Choice[] = [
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

/**
 * The same four, said from the other side.
 *
 * Separate copy rather than a shared string, because every one of these
 * sentences is about somebody else's phone buzzing. "Quiet for an hour
 * first" describes your own inbox; "an hour to reply on their own" describes
 * what you are doing to a friend, and those are not the same sentence even
 * though they are the same number.
 */
const REPLY_WAIT_CHOICES: readonly Choice[] = [
  {
    value: 'immediately',
    label: 'Immediately',
    effect: 'They are nudged as soon as Tok-Tok notices the question.',
  },
  {
    value: 'after_1h',
    label: 'After 1 hour',
    effect: 'An hour to reply on their own before anything is said.',
  },
  {
    value: 'after_4h',
    label: 'After 4 hours',
    effect: 'Half a working day. The default, because most replies arrive by themselves.',
  },
  {
    value: 'when_i_ask',
    label: 'Only when I ask',
    effect: 'Nobody is chased and you are not told. The question waits in Theirs.',
  },
] as const;

function DelayPicker({
  field,
  choices,
  title,
  caption,
  footnote,
  value,
  onChanged,
}: {
  /** The column on `/v1/users/me` this writes to. */
  field: 'open_task_reminders' | 'reply_wait';
  choices: readonly Choice[];
  title: string;
  caption: string;
  footnote: string;
  value: string;
  onChanged: (next: DelayChoice) => void;
}) {
  const theme = useTheme();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function choose(next: DelayChoice) {
    if (busy || next === value) return;
    setBusy(true);
    setError(null);
    try {
      const { data, error: refused } = await api.PATCH('/v1/users/me', {
        body: { [field]: next },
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
        <Text style={[typeScale.bodyMedium, { color: theme.color.ink }]}>{title}</Text>
        {/* Says which tasks this is about. "Open tasks" on its own sounds
            like every task, and somebody reading it would reasonably expect
            this to change when their deadline reminders arrive. */}
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>{caption}</Text>
      </View>

      {choices.map((choice) => {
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
            <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>{choice.effect}</Text>
          </Pressable>
        );
      })}

      {/* The part that is not configurable, said once rather than repeated
          on every option. Somebody choosing a delay is deciding when the
          asking starts, not how often it repeats — and finding out about the
          repeat afterwards is how a setting feels like a trick. */}
      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>{footnote}</Text>

      {error && <Text style={[typeScale.label, { color: theme.color.danger }]}>{error}</Text>}
    </View>
  );
}

export function OpenTaskSettings({
  value,
  onChanged,
}: {
  value: string;
  onChanged: (next: DelayChoice) => void;
}) {
  return (
    <DelayPicker
      field="open_task_reminders"
      choices={OPEN_TASK_CHOICES}
      title="Remind me about open tasks"
      caption="Tasks with no time and no place. Ones with a deadline or a place are unaffected."
      footnote="Once it starts, it reminds you every 15 minutes — every 5 for important and medical tasks — until you mark it done or snooze it."
      value={value}
      onChanged={onChanged}
    />
  );
}

export function ReplyWaitSettings({
  value,
  onChanged,
}: {
  value: string;
  onChanged: (next: DelayChoice) => void;
}) {
  return (
    <DelayPicker
      field="reply_wait"
      choices={REPLY_WAIT_CHOICES}
      title="Chase a reply I am waiting for"
      caption="When you ask somebody something and they have not answered. Your setting, not theirs."
      footnote="Then every 15 minutes — they hear that you are waiting, you hear that there has been no reply — until they answer or you stop asking."
      value={value}
      onChanged={onChanged}
    />
  );
}
