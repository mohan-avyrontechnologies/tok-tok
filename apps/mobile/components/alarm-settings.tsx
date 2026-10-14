/**
 * How long a reminder rings before it gives up.
 *
 * Its own panel rather than a row inside the announcement settings, because
 * it is a different feature that happens to also be about sound. Somebody
 * looking for "why does my reminder stop" should not have to find it under
 * spoken announcements.
 *
 * Local to this phone, like the app lock and the speaking speed, and for the
 * same reason: a person with a phone by the bed and a tablet in a drawer
 * wants different answers, and syncing would impose one on both.
 *
 * ## Why there is a cap to configure at all
 *
 * An alarm that loops for ever is a phone nobody can rescue from a locked
 * drawer. The ringer stops on Done, on Snooze and when the screen locks, and
 * this is the backstop for when none of those happens because nobody is
 * there. Five minutes was a fixed value before this screen existed; it stays
 * the default so an upgrade changes nothing for anybody who does not come
 * looking.
 */
import { useState } from 'react';
import { Platform, Pressable, Text, View } from 'react-native';

import { ringsNatively } from '@/lib/alarms';
import { RING_MINUTES, type RingMinutes } from '@/lib/playback';
import { playback, savePlayback } from '@/lib/playback-store';
import { useTheme, type as typeScale } from '@/lib/theme';

export function AlarmSettings() {
  const theme = useTheme();
  const [minutes, setMinutes] = useState<RingMinutes>(() => playback().ringMinutes);

  // Off Android there is no alarm ringer at all, and on a build without the
  // native module the duration is whatever the bundled sound's length is —
  // the system plays it once and nothing can stop it early, so a control
  // claiming otherwise would be a lie.
  if (Platform.OS !== 'android' || !ringsNatively()) return null;

  return (
    <View style={{ gap: theme.space[3] }}>
      <Text style={[typeScale.label, { color: theme.color.inkMid }]}>Reminder ring time</Text>

      <View style={{ flexDirection: 'row', gap: theme.space[2] }}>
        {RING_MINUTES.map((option) => {
          const on = option === minutes;
          return (
            <Pressable
              key={option}
              onPress={() => {
                setMinutes(option);
                void savePlayback({ ringMinutes: option });
              }}
              accessibilityRole="radio"
              accessibilityState={{ selected: on }}
              accessibilityLabel={`Ring for ${option} ${option === 1 ? 'minute' : 'minutes'}`}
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
                style={[typeScale.body, { color: on ? theme.color.accent : theme.color.ink }]}
              >
                {option} min
              </Text>
            </Pressable>
          );
        })}
      </View>

      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
        A reminder rings until you press Done or Snooze, or until the screen locks. This is how
        long it keeps trying if nobody answers. Takes effect from the next time the app opens.
      </Text>
    </View>
  );
}
