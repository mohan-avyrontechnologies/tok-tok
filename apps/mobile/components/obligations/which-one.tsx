/**
 * "for Hari — which one? tap to pick"
 *
 * Shown on a task whose owner is still a question. Two people called Hari,
 * or nobody called Hari, and the product refused to guess — so the row sits
 * with whoever said the sentence, chases nobody, and asks.
 *
 * ## Why the row rather than a card
 *
 * Because the question keeps. Picking the better-scoring Hari is a coin toss
 * that ends with somebody else's task on somebody's list, and dropping the
 * row means a commitment said out loud leaves no trace — both have shipped,
 * and both are worse than a line of text that waits. A card would have to be
 * answered now or be gone; this can be answered when the answer is known.
 *
 * ## What it shows
 *
 * Full names, because the display name is the first name and two namesakes
 * have the same one — a picker offering "Hari" and "Hari" has asked a
 * question it refuses to help with. The owner's own nickname for each person
 * sits beside it, because "Hari Prasad (Hari anna)" is usually the line that
 * makes the answer obvious.
 *
 * The match percentage is shown too, exactly as the voice picker shows it.
 * Somebody choosing between two people deserves to know the product had no
 * idea — a confident-looking list of two is a worse thing to read than an
 * honest one.
 */
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, Text, View } from 'react-native';

import { api } from '@/lib/api';
import type { ObligationFlow, ViewItem } from '@/lib/obligations';
import { useTheme, type as typeScale } from '@/lib/theme';

type Person = {
  user_id: string;
  display_name: string;
  full_name: string;
  known_as?: string | null;
  confidence: number;
};

export function WhichOne({
  item,
  flow,
  opened,
  onOpenedChange,
}: {
  item: ViewItem;
  flow: ObligationFlow;
  opened: boolean;
  onOpenedChange: (next: boolean) => void;
}) {
  const theme = useTheme();
  const [people, setPeople] = useState<Person[] | null>(null);
  const [reason, setReason] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const { data, error: refused } = await api.GET('/v1/obligations/{obligation_id}/who', {
        params: { path: { obligation_id: item.id } },
      });
      if (refused || !data) {
        setError('Could not work out who that could be.');
        return;
      }
      setPeople(data.people as Person[]);
      setReason(data.reason);
    } catch {
      setError('Could not reach Tok-Tok. Check your connection.');
    }
  }, [item.id]);

  // Only once it is opened. Every unsettled row would otherwise fetch its
  // own shortlist on mount, and a list of five of them is five requests for
  // a question nobody has tapped yet.
  useEffect(() => {
    if (opened && people === null && error === null) void load();
  }, [opened, people, error, load]);

  async function choose(person: Person) {
    if (busy) return;
    setBusy(person.user_id);
    setError(null);
    const why = await flow.sayWhoItIs(item, person.user_id);
    setBusy(null);
    if (why) setError(why);
    else onOpenedChange(false);
  }

  const asking = item.for_text ?? 'someone';

  return (
    <View style={{ gap: theme.space[2] }}>
      <Pressable
        onPress={() => onOpenedChange(!opened)}
        accessibilityRole="button"
        accessibilityState={{ expanded: opened }}
        accessibilityLabel={`for ${asking} — pick which one`}
        style={{ minHeight: 44, justifyContent: 'center' }}
      >
        <Text style={[typeScale.label, { color: theme.color.accent }]}>
          {`for ${asking} — which one? tap to pick`}
        </Text>
      </Pressable>

      {opened && (
        <View style={{ gap: theme.space[2] }}>
          {/* The product's own reason, in its own words. "Hari Prasad and
              Hari Kumar are too close to call" tells somebody what decision
              they are being asked to make. */}
          {reason && (
            <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>{reason}</Text>
          )}

          {people === null && error === null && <ActivityIndicator />}

          {people !== null && people.length === 0 && (
            /* A different question, and it needs a different answer. "Which
               Hari?" offers names to tap; this one has none to offer, and
               saying so beats an empty list under an instruction to choose. */
            <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
              {`Nobody in your contacts is called ${asking}. Add them, then tap again.`}
            </Text>
          )}

          {people?.map((person) => (
            <Pressable
              key={person.user_id}
              disabled={busy !== null}
              onPress={() => void choose(person)}
              accessibilityRole="button"
              accessibilityState={{ disabled: busy !== null }}
              style={{
                minHeight: 44,
                justifyContent: 'center',
                gap: 2,
                paddingHorizontal: theme.space[3],
                paddingVertical: theme.space[2],
                borderRadius: theme.radius.md,
                borderWidth: 1,
                borderColor: theme.color.rule,
                opacity: busy !== null && busy !== person.user_id ? 0.5 : 1,
              }}
            >
              <Text style={[typeScale.label, { color: theme.color.ink }]}>
                {person.full_name || person.display_name}
                {person.known_as ? ` (${person.known_as})` : ''}
              </Text>
              <Text
                style={[
                  typeScale.caption,
                  { color: theme.color.inkSoft, fontVariant: ['tabular-nums'] },
                ]}
              >
                {`${Math.round(person.confidence * 100)}% match`}
              </Text>
            </Pressable>
          ))}

          {people !== null && people.length > 0 && (
            /* Said once, here, rather than as a checkbox per person. The
               answer is remembered by default because that is what somebody
               means by answering — and they should know it, so that a
               genuine one-off is a thing they can go and correct rather than
               a surprise later. */
            <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
              {`Tok-Tok will remember who you mean by "${asking}" and stop asking.`}
            </Text>
          )}

          {error && <Text style={[typeScale.label, { color: theme.color.danger }]}>{error}</Text>}
        </View>
      )}
    </View>
  );
}
