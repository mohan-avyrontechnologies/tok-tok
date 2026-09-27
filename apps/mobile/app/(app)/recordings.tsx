/**
 * Meetings and calls, on a phone.
 *
 * One section rather than two, matching the web: they are one object —
 * audio, transcript, summary, the things somebody agreed to do — and only
 * the provenance differs. A filter says that better than a second screen
 * that slowly drifts out of step with the first.
 *
 * Nothing records yet. There is no capture, no model, no endpoint, and this
 * screen says so rather than offering a button that does nothing. A record
 * control that silently fails is worse than an empty room with a sign in it
 * — and on a phone, where recording is the whole reason somebody opened the
 * tab, it is worse still.
 *
 * The call filter carries its own message on purpose. Recording a phone
 * call is restricted on Android and not permitted on iOS, and somebody
 * planning around that feature should learn it here rather than after
 * waiting for it.
 */
import { useState } from 'react';
import { ScrollView, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { EmptyState, Screen } from '@/components/ui';
import { useTheme, type as typeScale } from '@/lib/theme';

const FILTERS = ['All', 'Meetings', 'Calls'] as const;
type Filter = (typeof FILTERS)[number];

export default function RecordingsScreen() {
  const theme = useTheme();
  const insets = useSafeAreaInsets();
  const [filter, setFilter] = useState<Filter>('All');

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
        <Text style={[typeScale.display, { color: theme.color.ink }]}>Recordings</Text>
        <Text style={[typeScale.body, { color: theme.color.inkSoft }]}>
          Meetings and calls, with transcripts and what was agreed.
        </Text>

        <View style={{ flexDirection: 'row', gap: theme.space[2] }}>
          {FILTERS.map((option) => {
            const selected = filter === option;
            return (
              <Text
                key={option}
                onPress={() => setFilter(option)}
                accessibilityRole="button"
                accessibilityState={{ selected }}
                style={[
                  typeScale.label,
                  {
                    color: selected ? theme.color.accent : theme.color.inkSoft,
                    backgroundColor: selected ? theme.color.accentWash : 'transparent',
                    borderWidth: 1,
                    borderColor: selected ? theme.color.accent : theme.color.rule,
                    borderRadius: 999,
                    paddingVertical: theme.space[2],
                    paddingHorizontal: theme.space[4],
                    overflow: 'hidden',
                  },
                ]}
              >
                {option}
              </Text>
            );
          })}
        </View>

        {/* Fixed height rather than flex: `EmptyState` fills its parent, and
            inside a scroll view's content container there is nothing to
            fill, so it would collapse to the height of its text. */}
        <View style={{ minHeight: 320 }}>
          {filter === 'Calls' ? (
            <EmptyState
              title="Call recording is not available yet"
              detail="Recording a phone call is restricted by Android and not permitted at all on iOS. The transcript and follow-up parts are being built first, and will work for any audio we are allowed to capture."
            />
          ) : (
            <EmptyState
              title="No recordings yet"
              detail="Meeting recordings will appear here with their transcript, a summary, the important points and any action items — in the language you choose."
            />
          )}
        </View>
      </ScrollView>
    </Screen>
  );
}
